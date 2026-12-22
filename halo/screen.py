"""Screen sync: per-LED colours from the edges of the captured screen."""
import time

import numpy as np

from .capture import Capture
from .colorutil import LUMA, SRGB_TO_LIN, saturate

ASPECTS = {"16:9": 16 / 9, "21:9": 64 / 27, "4:3": 4 / 3}


class ScreenMode:
    smooth = True          # use the engine's adaptive smoothing

    def __init__(self, layout, cfg, analyzer=None):
        self.layout = layout
        self.cfg = cfg
        self.analyzer = analyzer
        self.capture = None
        self.target = None
        self._cache = {}
        self._rect = None
        self._cand = None
        self._cand_since = 0.0
        # action flashes (whole-frame brightness spikes)
        self.flash = 0.0
        self.flash_color = np.ones(3, np.float32)
        self._lum_avg = None
        self._last_frame_t = time.monotonic()
        self._music_on = False

    # -- mode interface
    def activate(self):
        c = self.cfg["capture"]
        if self.capture is None:
            self.capture = Capture(self._on_frame, monitor=c["monitor"], fps=c["fps"],
                                   monitor_name=c.get("monitor_name"))
        self.capture.start()

    def deactivate(self):
        if self.capture:
            self.capture.stop()
        if self._music_on and self.analyzer:
            self.analyzer.stop()
            self._music_on = False
        self.flash = 0.0

    def render(self, t, dt):
        tgt = self.target
        if tgt is None:
            return None
        music = bool(self.cfg["look"].get("music_react")) and self.analyzer is not None
        if music != self._music_on:                         # start/stop listening as the setting changes
            (self.analyzer.start if music else self.analyzer.stop)()
            self._music_on = music
        if self.flash < 0.01 and not music:
            return tgt                                      # same object -> engine can idle
        out = tgt
        if music:
            an = self.analyzer
            lvl = min(1.0, an.level * 1.6)
            beat = an.beat
            an.beat = max(0.0, beat - dt * 5.0)
            peak = np.maximum(out.max(axis=1, keepdims=True), 1e-4)
            vivid = out / peak                              # the screen's own colours at full brightness
            out = out * (0.40 + 0.60 * lvl) + vivid * (0.55 * beat)
        if self.flash >= 0.01:
            out = out + self.flash_color[None, :] * self.flash
            self.flash *= float(np.exp(-dt / 0.16))
        return np.clip(out, 0, 1.5).astype(np.float32)

    # -- per captured frame (capture thread)
    def _on_frame(self, rgb):
        h, w, _ = rgb.shape
        flat = rgb.reshape(-1, 3)                               # small copy (160x90)
        c = self.cfg["capture"]
        aspect = c.get("aspect", "auto") if c.get("letterbox", True) else "off"
        if aspect == "auto":
            rect = self._content_rect(rgb)
        elif aspect in ASPECTS:
            rect = self._fixed_rect(w, h, ASPECTS[aspect])
        else:
            rect = (0, 0, w, h)
        idx, wts, starts = self._weights(w, h, rect)
        vals = SRGB_TO_LIN[flat[idx]] * wts[:, None]            # only the pixels the LEDs see
        tgt = np.add.reduceat(vals, starts, axis=0)
        sat = float(self.cfg["look"]["saturation"])
        if abs(sat - 1.0) > 1e-3:
            tgt = saturate(tgt, sat)
        if self.cfg["look"].get("screen_style") == "action":
            self._detect_flash(rgb)
        self.target = tgt.astype(np.float32)

    def _detect_flash(self, rgb):
        """Muzzle flashes / explosions anywhere in the picture -> a quick flash on the whole strip."""
        now = time.monotonic()
        fdt = min(0.2, now - self._last_frame_t)
        self._last_frame_t = now
        lin = SRGB_TO_LIN[rgb[::3, ::3]].reshape(-1, 3)        # sparse grid of the whole frame
        lum = lin @ LUMA
        mean = float(lum.mean())
        avg = self._lum_avg if self._lum_avg is not None else mean
        if mean > avg * 1.45 + 0.02 and mean > 0.035:
            k = min(1.0, (mean - avg * 1.2) / (avg + 0.06)) * float(self.cfg["look"].get("flash", 0.8))
            thr = np.quantile(lum, 0.92)
            col = lin[lum >= thr].mean(axis=0)
            col = col / max(float(col.max()), 1e-4)
            if k > self.flash:
                self.flash, self.flash_color = k, col.astype(np.float32)
        self._lum_avg = avg + (mean - avg) * (1 - np.exp(-fdt / 0.6))

    def _weights(self, w, h, rect):
        """Sparse per-LED sampling weights: (pixel indices, weights, segment starts)."""
        depth = float(self.cfg["capture"]["depth"])
        key = (w, h, rect, round(depth, 3))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        L = self.layout
        x0, y0, x1, y1 = rect
        cw, ch = max(1, x1 - x0), max(1, y1 - y0)
        X, Y = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
        inside = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        depth_px = max(2.0, depth * ch)
        M = np.zeros((L.n, h * w), np.float32)
        for i in range(L.n):
            side = L.side[i]
            if side in ("left", "right"):
                c = y0 + L.y[i] * ch
                spacing = ch / L.count[side]
                along = Y
                dist = (X - x0) if side == "left" else (x1 - X)
            else:
                c = x0 + L.x[i] * cw
                spacing = cw / L.count[side]
                along = X
                dist = (Y - y0) if side == "top" else (y1 - Y)
            wa = np.exp(-0.5 * ((along - c) / (spacing * 0.75)) ** 2)
            wd = np.where((dist >= 0) & (dist <= depth_px), 1.0 - 0.6 * dist / depth_px, 0.0)
            wgt = (wa * wd * inside).ravel()
            M[i] = wgt
        idx_list, w_list, starts, pos = [], [], [], 0
        for i in range(L.n):
            nz = np.nonzero(M[i] > 1e-3 * max(M[i].max(), 1e-12))[0]
            if nz.size == 0:                                     # degenerate: nearest pixel
                nz = np.array([int(np.argmax(M[i]))])
                wi = np.ones(1, np.float32)
            else:
                wi = M[i, nz] / M[i, nz].sum()
            starts.append(pos)
            pos += nz.size
            idx_list.append(nz)
            w_list.append(wi.astype(np.float32))
        hit = (np.concatenate(idx_list), np.concatenate(w_list), np.array(starts, np.int64))
        if len(self._cache) > 24:
            self._cache.clear()
        self._cache[key] = hit
        return hit

    @staticmethod
    def _fixed_rect(w, h, ratio):
        """Crop for a known movie shape (Ambit's 16:9 / 21:9 / 4:3 Movie presets)."""
        if ratio > w / h:                                        # wider: bars top & bottom
            y0 = int(round((h - w / ratio) / 2))
            return (0, y0, w, h - y0)
        x0 = int(round((w - h * ratio) / 2))                     # narrower: bars left & right
        return (x0, 0, w - x0, h)

    def _content_rect(self, rgb):
        """Detect movie black bars so LEDs follow the picture, not the bars."""
        h, w, _ = rgb.shape
        full = (0, 0, w, h)
        peak = rgb.max(axis=2)                                   # uint8, cheap
        thr = 18                                                 # ~0.006 linear
        rows = np.nonzero(peak.max(axis=1) > thr)[0]
        cols = np.nonzero(peak.max(axis=0) > thr)[0]
        if self._rect is None:
            self._rect = full
        if rows.size == 0 or cols.size == 0:
            return self._rect                                    # black frame: keep current
        y0, y1 = int(rows[0]), int(rows[-1]) + 1
        x0, x1 = int(cols[0]), int(cols[-1]) + 1
        cand = list(full)
        if y0 >= 2 and (h - y1) >= 2 and abs(y0 - (h - y1)) <= 3 and y0 <= h * 0.3:
            cand[1], cand[3] = y0, y1
        if x0 >= 2 and (w - x1) >= 2 and abs(x0 - (w - x1)) <= 3 and x0 <= w * 0.3:
            cand[0], cand[2] = x0, x1
        cand = tuple(cand)
        now = time.monotonic()
        if cand != self._cand:
            self._cand, self._cand_since = cand, now

        def area(r):
            return (r[2] - r[0]) * (r[3] - r[1])

        hold = 0.8 if area(cand) < area(self._rect) else 1.5
        if cand != self._rect and now - self._cand_since >= hold:
            self._rect = cand
        return self._rect
