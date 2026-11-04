"""Screen sync: per-LED colours from the edges of the captured screen."""
import time

import numpy as np

from .capture import Capture
from .colorutil import SRGB_TO_LIN, saturate

ASPECTS = {"16:9": 16 / 9, "21:9": 64 / 27, "4:3": 4 / 3}


class ScreenMode:
    smooth = True          # use the engine's adaptive smoothing

    def __init__(self, layout, cfg):
        self.layout = layout
        self.cfg = cfg
        self.capture = None
        self.target = None
        self._cache = {}
        self._rect = None
        self._cand = None
        self._cand_since = 0.0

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

    def render(self, t, dt):
        return self.target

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
        self.target = tgt.astype(np.float32)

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
