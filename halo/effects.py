"""Data-driven light scenes: palette + motion (+ overlay) + parameters.

A scene is plain JSON, so the editor, the presets and the AI all produce the same thing:
    {"title": "Chase", "palette": ["#00e5ff", "#7a5cff"], "motion": "comet", "overlay": "none",
     "speed": 0.5, "intensity": 0.5, "brightness": 0.9, "background": 0.0,
     "tail": 0.35, "count": 1, "direction": "cw", "accent": "#ffffff"}

background = level of the LEDs that are "not in use" (0 = fully off), for effects with moving
lights (comet, scanner, rebound, shuttle, marquee, open_close, rise, random, twinkle, northstar).
motion "paint" uses "leds": one hex colour per LED (+ "rotate" -1..1 to spin them).
"""
import zlib

import numpy as np

from .colorutil import hex_to_rgb, hsv_to_rgb, is_hex, srgb_to_linear

MOTION_INFO = {
    "static": ("Solid / gradient", "Still colours, mirrored from the bottom middle"),
    "gradient": ("Gradient flow", "Gradient that slowly travels round"),
    "breathe": ("Breathe", "Slow pulse"),
    "wave": ("Wave", "Colours travel round the screen"),
    "flow": ("Colour flow", "Whole strip one colour, cycling through the palette"),
    "symmetry": ("Symmetry", "Colours rise from the bottom middle up both sides"),
    "two_side": ("Two sides", "Colours flow from the top down both sides"),
    "rolling": ("Rolling", "Rolling, floating colour waves"),
    "drift": ("Drift", "Organic slow blobs (nature)"),
    "wind": ("Wind", "Gusts sweeping across"),
    "aurora": ("Aurora", "Ribbons along the top"),
    "fire": ("Fire", "Flames, hotter at the bottom"),
    "candle": ("Candle", "Warm flicker"),
    "twinkle": ("Twinkle / sparkle", "Random sparkles (background 0 = only sparkles on)"),
    "rainbow": ("Rainbow", "Hue cycle"),
    "ocean": ("Ocean", "Rolling waves"),
    "comet": ("Comet / chase", "Moving light(s) with a tail, everything else off"),
    "scanner": ("Scanner", "One light bouncing end to end with a tail"),
    "rebound": ("Rebound", "A colour band bouncing back and forth"),
    "shuttle": ("Shuttle", "Several bands shuttling back and forth"),
    "marquee": ("Marquee", "Theatre-style marching lights"),
    "open_close": ("Open / close", "Fills out from the bottom middle and back"),
    "rise": ("Rise", "Fills up both sides from the bottom, then restarts"),
    "flash": ("Flash", "Jumps between palette colours"),
    "random": ("Random pixels", "Random LEDs light up and fade"),
    "northstar": ("North star", "A bright star at the top with a soft glow"),
    "paint": ("Paint LEDs", "You choose every LED's colour (optionally spinning)"),
}
MOTIONS = tuple(MOTION_INFO)
OVERLAYS = ("none", "breathe", "sparkle", "flicker", "rise", "marquee", "northstar")
DIRECTIONS = ("cw", "ccw", "mirror")
_BG_DEFAULT = {"twinkle": 0.6, "northstar": 0.2}


def normalize_scene(sc):
    sc = dict(sc or {})
    pal = [c for c in sc.get("palette", []) if is_hex(c)] or ["#ffb46b"]
    sc["palette"] = pal[:8]
    sc["motion"] = sc.get("motion") if sc.get("motion") in MOTIONS else "static"
    sc["overlay"] = sc.get("overlay") if sc.get("overlay") in OVERLAYS else "none"
    sc["direction"] = sc.get("direction") if sc.get("direction") in DIRECTIONS else "cw"
    for k, d in (("speed", 0.4), ("intensity", 0.5), ("brightness", 0.8), ("tail", 0.3),
                 ("background", _BG_DEFAULT.get(sc["motion"], 0.0))):
        try:
            sc[k] = float(min(1.0, max(0.0, float(sc.get(k, d)))))
        except (TypeError, ValueError):
            sc[k] = d
    try:
        sc["rotate"] = float(min(1.0, max(-1.0, float(sc.get("rotate", 0.0)))))
    except (TypeError, ValueError):
        sc["rotate"] = 0.0
    try:
        sc["count"] = int(min(8, max(1, int(sc.get("count", 1)))))
    except (TypeError, ValueError):
        sc["count"] = 1
    if not is_hex(sc.get("accent", "")):
        sc["accent"] = pal[-1]
    leds = sc.get("leds")
    sc["leds"] = [c if is_hex(c) else "#000000" for c in leds] if isinstance(leds, list) and leds else None
    name = sc.get("title") or sc.get("name") or "custom"
    sc["title"] = str(name)[:40]
    sc["name"] = sc["title"]
    return sc


class Noise2:
    """Smooth 2-D value noise, vectorised."""

    def __init__(self, seed):
        self.t = np.random.default_rng(seed).random((256, 256)).astype(np.float32)

    def __call__(self, x, y):
        x = np.asarray(x, np.float32)
        y = np.asarray(y, np.float32)
        xi, yi = np.floor(x), np.floor(y)
        fx, fy = x - xi, y - yi
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        xi, yi = xi.astype(np.int64) & 255, yi.astype(np.int64) & 255
        x1, y1 = (xi + 1) & 255, (yi + 1) & 255
        t = self.t
        a = t[xi, yi] + (t[x1, yi] - t[xi, yi]) * fx
        b = t[xi, y1] + (t[x1, y1] - t[xi, y1]) * fx
        return a + (b - a) * fy

    def fbm(self, x, y, octaves=3):
        s, amp, tot = 0.0, 1.0, 0.0
        for k in range(octaves):
            f = 2.0 ** k
            s = s + amp * self(x * f + 17.3 * k, y * f - 9.1 * k)
            tot += amp
            amp *= 0.5
        return s / tot


def _stretch(v, k=1.9):
    return np.clip((v - 0.5) * k + 0.5, 0.0, 1.0)


def _tri(x):
    """0 -> 1 -> 0 triangle wave, period 2."""
    return 1.0 - np.abs((np.asarray(x, np.float32) % 2.0) - 1.0)


def _smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Palette:
    def __init__(self, colors):
        self.enc = np.array([hex_to_rgb(c) for c in colors], np.float32)   # sRGB 0..1
        self.lin = srgb_to_linear(self.enc)

    def __len__(self):
        return len(self.enc)

    def __call__(self, s, cyclic=False):
        s = np.asarray(s, np.float32)
        n = len(self.enc)
        if n == 1:
            return np.broadcast_to(self.lin[0], s.shape + (3,)).copy()
        if cyclic:
            pos = (s % 1.0) * n
            i0 = np.floor(pos).astype(np.int64) % n
            i1 = (i0 + 1) % n
            f = pos - np.floor(pos)
        else:
            pos = np.clip(s, 0, 1) * (n - 1)
            i0 = np.clip(np.floor(pos).astype(np.int64), 0, n - 2)
            i1 = i0 + 1
            f = pos - i0
        mix = self.enc[i0] * (1 - f)[..., None] + self.enc[i1] * f[..., None]
        return srgb_to_linear(mix)

    def step(self, k):
        return self.lin[int(k) % len(self.lin)]


class SceneMode:
    smooth = False          # scenes are smooth by design; the engine only applies a tiny filter

    def __init__(self, scene, layout):
        self.scene = normalize_scene(scene)
        self.layout = layout
        n = layout.n
        self.pal = Palette(self.scene["palette"])
        self.accent = srgb_to_linear(hex_to_rgb(self.scene["accent"]))
        seed = zlib.crc32(self.scene["title"].encode()) & 0xFFFF
        self.noise = Noise2(seed)
        self.rng = np.random.default_rng(seed + 1)
        self.spark = np.zeros(n, np.float32)
        self.ov_spark = np.zeros(n, np.float32)
        self.rand_col = np.zeros((n, 3), np.float32)
        self.rand_lvl = np.zeros(n, np.float32)
        self.idx = np.arange(n, dtype=np.float32)
        leds = self.scene.get("leds")
        if leds:
            arr = np.array([hex_to_rgb(c) for c in leds], np.float32)
            if len(arr) != n:                                   # resample to the strip length
                src = np.linspace(0, 1, len(arr))
                arr = np.stack([np.interp(np.linspace(0, 1, n), src, arr[:, c]) for c in range(3)], axis=1)
            self.leds = srgb_to_linear(arr)
        else:
            self.leds = self.pal(self.layout.u, cyclic=True)
        self._fn = getattr(self, "_m_" + self.scene["motion"], self._m_static)

    def activate(self):
        pass

    def deactivate(self):
        pass

    # ------------------------------------------------------------------ helpers
    @property
    def rate(self):
        return 0.05 + 0.95 * self.scene["speed"]

    def _coord(self):
        """Path coordinate in [0,1] and whether it wraps (loop) or not (mirror)."""
        d = self.scene["direction"]
        if d == "mirror":
            return self.layout.sym, False, 1.0
        return self.layout.u, True, (1.0 if d == "cw" else -1.0)

    def _base(self):
        return self.pal(self.layout.sym)

    def _with_bg(self, lit, inten):
        """Mix lit colours (n,3) with the dimmed background by per-LED intensity (n,)."""
        bg = self.scene["background"]
        inten = np.clip(inten, 0, 1)[:, None]
        out = lit * inten
        if bg > 0:
            out = out + self._base() * bg * (1 - inten)
        return out

    # ------------------------------------------------------------------ main
    @property
    def static(self):
        sc = self.scene
        return sc["overlay"] == "none" and (sc["motion"] == "static" or (sc["motion"] == "paint" and abs(sc["rotate"]) < 1e-3))

    def render(self, t, dt):
        if self.static:                                     # identical every frame: compute once
            if getattr(self, "_static_cache", None) is None:
                self._static_cache = (np.clip(self._fn(t, dt), 0, None) * self.scene["brightness"]).astype(np.float32)
            return self._static_cache
        col = self._fn(t, dt)
        ov = self.scene["overlay"]
        if ov != "none":
            col = self._overlay(ov, col, t, dt)
        return (np.clip(col, 0, None) * self.scene["brightness"]).astype(np.float32)

    # ------------------------------------------------------------------ classic motions
    def _m_static(self, t, dt):
        return self._base()

    def _m_gradient(self, t, dt):
        _, _, sign = self._coord()
        return self.pal(self.layout.u + sign * t * self.rate * 0.06, cyclic=True)

    def _m_breathe(self, t, dt):
        b = 1.0 - self.scene["intensity"] * 0.65 * (0.5 - 0.5 * np.cos(2 * np.pi * t * (0.04 + 0.3 * self.scene["speed"])))
        return self._base() * b

    def _m_wave(self, t, dt):
        _, _, sign = self._coord()
        return self.pal(self.layout.u - sign * t * (0.02 + 0.2 * self.scene["speed"]), cyclic=True)

    def _m_flow(self, t, dt):
        s = t * self.rate * 0.12 + self.layout.sym * 0.25 * self.scene["intensity"]
        return self.pal(s, cyclic=True)

    def _m_symmetry(self, t, dt):
        return self.pal(self.layout.sym - t * self.rate * 0.25, cyclic=True)

    def _m_two_side(self, t, dt):
        return self.pal(self.layout.sym + t * self.rate * 0.25, cyclic=True)

    def _m_rolling(self, t, dt):
        u, (_, _, sign) = self.layout.u, self._coord()
        b = 0.55 + 0.45 * (0.5 + 0.5 * np.sin(2 * np.pi * (u * 3 - sign * t * self.rate * 0.5)))
        return self.pal(u * 1.5 - sign * t * self.rate * 0.2, cyclic=True) * b[:, None]

    def _m_drift(self, t, dt):
        L, N, sp, it = self.layout, self.noise, self.scene["speed"], self.scene["intensity"]
        s = _stretch(N.fbm(1.4 * L.cx + t * (0.03 + 0.25 * sp), 1.4 * L.cy + 5.0))
        b = 1.0 - it * 0.5 * N.fbm(2.3 * L.cx - t * (0.04 + 0.3 * sp) + 40.0, 2.3 * L.cy + 13.0)
        return self.pal(s) * b[:, None]

    def _m_wind(self, t, dt):
        L, N, sp, it = self.layout, self.noise, self.scene["speed"], self.scene["intensity"]
        base = self.pal(_stretch(N.fbm(1.1 * L.cx + t * 0.04 * (0.3 + sp), 1.1 * L.cy + 3.0))) * 0.6
        a = 2 * np.pi * (L.u - t * (0.03 + 0.25 * sp))
        g = N.fbm(2.2 * np.cos(a) + 50.0, 2.2 * np.sin(a) + 20.0)
        gust = np.clip((g - 0.52) * 3.4, 0, 1) ** 1.4 * it
        return base * (1 - 0.35 * gust)[:, None] + self.accent[None, :] * (0.85 * gust)[:, None]

    def _m_aurora(self, t, dt):
        L, N, sp, it = self.layout, self.noise, self.scene["speed"], self.scene["intensity"]
        top = np.clip(1.15 - L.y * 1.1, 0.15, 1.0)
        r1 = N.fbm(1.4 * L.cx + t * (0.02 + 0.12 * sp), 1.4 * L.cy + t * (0.01 + 0.05 * sp))
        band = np.clip((r1 - 0.40) * 2.8, 0, 1)
        hue = _stretch(N.fbm(0.9 * L.cx - t * (0.015 + 0.06 * sp) + 9.0, 0.9 * L.cy))
        return self.pal(hue) * (0.10 + 0.90 * band * top * (0.5 + 0.5 * it))[:, None]

    def _m_fire(self, t, dt):
        L, N, sp = self.layout, self.noise, self.scene["speed"]
        fl = N.fbm(2.6 * L.cx + t * (0.6 + 2.2 * sp), 2.6 * L.cy - t * (0.9 + 3.0 * sp))
        heat = np.clip(fl * 1.4 - 0.25 + 0.30 * L.y, 0, 1)
        return self.pal(heat) * (0.30 + 0.70 * heat)[:, None]

    def _m_candle(self, t, dt):
        L, N, sp, it = self.layout, self.noise, self.scene["speed"], self.scene["intensity"]
        g = N.fbm(np.full(L.n, t * (1.0 + 3.0 * sp)), L.sym * 0.6)
        b = 0.72 + 0.55 * (g - 0.5) * (0.4 + it)
        return self.pal(0.25 + 0.5 * L.sym) * np.clip(b, 0.3, 1.1)[:, None]

    def _m_twinkle(self, t, dt):
        L, N, sp, it = self.layout, self.noise, self.scene["speed"], self.scene["intensity"]
        base = self.pal(_stretch(N.fbm(1.4 * L.cx + t * 0.02 * (0.3 + sp), 1.4 * L.cy))) * self.scene["background"]
        self.spark *= np.exp(-dt * (1.2 + 3.0 * sp))
        born = self.rng.random(L.n) < dt * (0.03 + 0.25 * sp) * (0.3 + it) * (1.0 if self.scene["background"] > 0.05 else 2.0)
        self.spark[born] = 1.0
        s = self.spark[:, None] ** 1.5
        sparkle = self.pal(L.u * 3.0, cyclic=True) if len(self.pal) > 2 else self.accent[None, :]   # serial-light colours
        return base * (1 - 0.4 * s) + sparkle * s

    def _m_rainbow(self, t, dt):
        _, _, sign = self._coord()
        return srgb_to_linear(hsv_to_rgb(self.layout.u - sign * t * (0.02 + 0.25 * self.scene["speed"]), 1.0, 1.0))

    def _m_ocean(self, t, dt):
        L, N, sp = self.layout, self.noise, self.scene["speed"]
        w1 = 0.5 + 0.5 * np.sin(2 * np.pi * (L.u * 3.0 - t * (0.03 + 0.2 * sp)))
        w2 = N.fbm(1.4 * L.cx + t * (0.02 + 0.1 * sp), 1.4 * L.cy - t * 0.03)
        return self.pal(_stretch(0.55 * w1 + 0.45 * w2)) * (0.6 + 0.4 * w2)[:, None]

    # ------------------------------------------------------------------ moving-light motions
    def _m_comet(self, t, dt):
        n = self.layout.n
        coord, wraps, sign = self._coord()
        heads_n = self.scene["count"]
        tail = 0.02 + self.scene["tail"] * 0.4
        lead_w = 1.2 / n
        speed = 0.04 + 0.6 * self.scene["speed"]
        if wraps:
            heads = (sign * t * speed + np.arange(heads_n) / heads_n) % 1.0
            behind = ((heads[:, None] - coord[None, :]) * sign) % 1.0
            ahead = ((coord[None, :] - heads[:, None]) * sign) % 1.0
        else:                                   # mirror: from bottom middle up both sides, restart
            heads = (t * speed * 1.6 + np.arange(heads_n) / heads_n) % 1.25
            behind = heads[:, None] - coord[None, :]
            ahead = -behind
            behind = np.where(behind < 0, 9.0, behind)
            ahead = np.where(ahead < 0, 9.0, ahead)
        inten = np.maximum(np.clip(1 - behind / tail, 0, 1) ** 1.8,
                           np.clip(1 - ahead / lead_w, 0, 1))          # (heads, n)
        if heads_n == 1 and len(self.pal) > 1:
            lit = self.pal(np.clip(behind[0] / tail, 0, 1))
            return self._with_bg(lit, inten[0])
        cols = np.stack([self.pal.step(k) for k in range(heads_n)])     # (heads, 3)
        lit = (inten[:, :, None] * cols[:, None, :]).sum(axis=0)
        total = inten.max(axis=0)
        return self._with_bg(np.where(total[:, None] > 0, lit / np.maximum(total, 1e-6)[:, None], 0), total)

    def _m_scanner(self, t, dt):
        n = self.layout.n
        coord, wraps, _ = self._coord()
        speed = 0.05 + 0.7 * self.scene["speed"]
        phase = t * speed * 2
        pos = _tri(phase)
        moving_up = (phase % 2.0) < 1.0
        d = (pos - coord) if moving_up else (coord - pos)          # >0 behind the head
        tail = 0.01 + self.scene["tail"] * 0.3
        lead_w = 1.2 / n
        inten = np.where(d >= 0, np.exp(-d / max(tail, 1e-3) * 2.2), np.clip(1 + d / lead_w, 0, 1))
        k = int(phase)                                             # new colour each pass
        lit = np.broadcast_to(self.pal.step(k), (n, 3))
        return self._with_bg(lit, inten)

    def _m_rebound(self, t, dt):
        coord, _, _ = self._coord()
        phase = t * (0.05 + 0.6 * self.scene["speed"]) * 2
        pos = _tri(phase)
        width = 0.05 + self.scene["tail"] * 0.3
        inten = np.clip(1 - np.abs(coord - pos) / width, 0, 1) ** 1.2
        lit = np.broadcast_to(self.pal.step(int(phase)), (self.layout.n, 3))
        return self._with_bg(lit, inten)

    def _m_shuttle(self, t, dt):
        coord, _, _ = self._coord()
        n, k = self.layout.n, self.scene["count"]
        width = 0.03 + self.scene["tail"] * 0.15
        lit = np.zeros((n, 3), np.float32)
        total = np.zeros(n, np.float32)
        for j in range(k):
            pos = _tri(t * (0.05 + 0.6 * self.scene["speed"]) * (1.0 + 0.23 * j) * 2 + j * 0.61)
            inten = np.clip(1 - np.abs(coord - pos) / width, 0, 1)
            lit += inten[:, None] * self.pal.step(j)
            total = np.maximum(total, inten)
        return self._with_bg(np.where(total[:, None] > 0, lit / np.maximum(total, 1e-6)[:, None], 0), total)

    def _marquee_mask(self, t):
        spacing = 2 + self.scene["count"]
        _, _, sign = self._coord()
        v = (self.idx - sign * t * (1.0 + 14.0 * self.scene["speed"])) % spacing
        return np.clip(1 - v, 0, 1) + np.clip(v - (spacing - 1), 0, 1)

    def _m_marquee(self, t, dt):
        return self._with_bg(self.pal(self.layout.u, cyclic=True), self._marquee_mask(t))

    def _m_open_close(self, t, dt):
        L = self.layout
        phase = t * (0.05 + 0.6 * self.scene["speed"]) * 1.4
        f = _tri(phase) * 1.08
        inten = _smooth01((f - L.sym) / 0.05 + 0.5)
        k = int(phase / 2)
        return self._with_bg(np.broadcast_to(self.pal.step(k), (L.n, 3)), inten)

    def _rise_mask(self, t):
        f = (t * (0.05 + 0.6 * self.scene["speed"]) * 0.8) % 1.3
        fade = np.clip(1 - (f - 1.05) / 0.25, 0, 1) if f > 1.05 else 1.0
        return _smooth01((f - self.layout.sym) / 0.05 + 0.5) * fade

    def _m_rise(self, t, dt):
        return self._with_bg(self._base(), self._rise_mask(t))

    def _m_flash(self, t, dt):
        phase = t * (0.2 + 2.0 * self.scene["speed"])
        k = int(np.floor(phase))
        fr = phase - k
        edge = 0.06 + 0.4 * (1 - self.scene["intensity"])
        mix = _smooth01((fr - (1 - edge)) / edge)
        c = self.pal.step(k) * (1 - mix) + self.pal.step(k + 1) * mix
        return np.broadcast_to(c, (self.layout.n, 3)).copy()

    def _m_random(self, t, dt):
        n, sp = self.layout.n, self.scene["speed"]
        self.rand_lvl *= np.exp(-dt * (0.8 + 3.0 * sp))
        born = self.rng.random(n) < dt * (0.3 + 5.0 * sp) * (0.3 + self.scene["intensity"])
        if born.any():
            picks = self.rng.integers(0, len(self.pal), int(born.sum()))
            self.rand_col[born] = self.pal.lin[picks]
            self.rand_lvl[born] = 1.0
        return self._with_bg(self.rand_col, self.rand_lvl)

    def _star(self, t):
        L = self.layout
        d = np.abs(((L.u - self._u_top_mid()) + 0.5) % 1.0 - 0.5)
        pulse = 0.75 + 0.25 * np.sin(2 * np.pi * t * (0.1 + 0.5 * self.scene["speed"]))
        return np.exp(-(d / 0.035) ** 2) * pulse

    def _u_top_mid(self):
        L = self.layout
        top = np.nonzero(L.side == "top")[0]
        return float(L.u[top].mean()) if top.size else 0.5

    def _m_northstar(self, t, dt):
        star = self._star(t)
        base = self._base() * self.scene["background"]
        return base * (1 - star[:, None]) + self.accent[None, :] * star[:, None]

    def _m_paint(self, t, dt):
        rot = self.scene["rotate"]
        if abs(rot) < 1e-3:
            return self.leds.copy()
        n = self.layout.n
        shift = (t * rot * 0.25 * n) % n
        f_idx = (self.idx - shift) % n
        i0 = np.floor(f_idx).astype(np.int64) % n
        f = (f_idx - np.floor(f_idx))[:, None]
        return self.leds[i0] * (1 - f) + self.leds[(i0 + 1) % n] * f

    # ------------------------------------------------------------------ overlays (Ambit "effects")
    def _overlay(self, ov, col, t, dt):
        sp, it = self.scene["speed"], self.scene["intensity"]
        if ov == "breathe":
            return col * (1.0 - 0.6 * max(it, 0.3) * (0.5 - 0.5 * np.cos(2 * np.pi * t * (0.05 + 0.3 * sp))))
        if ov == "flicker":
            g = self.noise.fbm(self.idx * 0.37 + t * (2.0 + 5.0 * sp), t * 0.7)
            return col * np.clip(0.55 + 0.7 * g, 0.3, 1.15)[:, None]
        if ov == "sparkle":
            n = self.layout.n
            self.ov_spark *= np.exp(-dt * (2.0 + 3.0 * sp))
            self.ov_spark[self.rng.random(n) < dt * (0.08 + 0.4 * sp)] = 1.0
            s = self.ov_spark[:, None] ** 1.5
            return col * (1 - 0.5 * s) + self.accent[None, :] * s
        if ov == "rise":
            return col * self._rise_mask(t)[:, None]
        if ov == "marquee":
            return col * (0.15 + 0.85 * self._marquee_mask(t))[:, None]
        if ov == "northstar":
            star = self._star(t)[:, None]
            return col * (1 - star) + self.accent[None, :] * star
        return col
