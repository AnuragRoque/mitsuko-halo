"""Data-driven light scenes: palette + motion + speed/intensity/brightness.

A scene is plain JSON, so the AI can invent new ones:
    {"name": "forest", "palette": ["#06290f", "#2e7d32", "#a5d66b"], "motion": "drift",
     "speed": 0.3, "intensity": 0.55, "brightness": 0.75, "accent": "#d8f5a2"}
"""
import zlib

import numpy as np

from .colorutil import hex_to_rgb, hsv_to_rgb, is_hex, srgb_to_linear

MOTIONS = ("static", "breathe", "wave", "drift", "wind", "aurora", "fire", "candle",
           "twinkle", "rainbow", "ocean")


def normalize_scene(sc):
    sc = dict(sc or {})
    pal = [c for c in sc.get("palette", []) if is_hex(c)] or ["#ffb46b"]
    sc["palette"] = pal[:8]
    sc["motion"] = sc.get("motion") if sc.get("motion") in MOTIONS else "static"
    for k, d in (("speed", 0.4), ("intensity", 0.5), ("brightness", 0.8)):
        try:
            sc[k] = float(min(1.0, max(0.0, float(sc.get(k, d)))))
        except (TypeError, ValueError):
            sc[k] = d
    if not is_hex(sc.get("accent", "")):
        sc["accent"] = pal[-1]
    sc["name"] = str(sc.get("name", "custom"))[:40]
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


class Palette:
    def __init__(self, colors):
        self.enc = np.array([hex_to_rgb(c) for c in colors], np.float32)   # sRGB 0..1

    def __call__(self, s, cyclic=False):
        s = np.asarray(s, np.float32)
        n = len(self.enc)
        if n == 1:
            return np.broadcast_to(srgb_to_linear(self.enc[0]), s.shape + (3,)).copy()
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


class SceneMode:
    smooth = False          # scenes are smooth by design; engine only applies a tiny filter

    def __init__(self, scene, layout):
        self.scene = normalize_scene(scene)
        self.layout = layout
        self.pal = Palette(self.scene["palette"])
        self.accent = srgb_to_linear(hex_to_rgb(self.scene["accent"]))
        seed = zlib.crc32(self.scene["name"].encode()) & 0xFFFF
        self.noise = Noise2(seed)
        self.spark = np.zeros(layout.n, np.float32)
        self.rng = np.random.default_rng(seed + 1)

    def activate(self):
        pass

    def deactivate(self):
        pass

    def render(self, t, dt):
        sc, L, N = self.scene, self.layout, self.noise
        sp, it, m = sc["speed"], sc["intensity"], sc["motion"]
        u, sym, cx, cy = L.u, L.sym, L.cx, L.cy
        R = 1.4

        if m == "static":
            col = self.pal(sym)
        elif m == "breathe":
            rate = 0.04 + 0.30 * sp
            b = 1.0 - it * 0.65 * (0.5 - 0.5 * np.cos(2 * np.pi * t * rate))
            col = self.pal(sym) * b
        elif m == "wave":
            col = self.pal(u * 1.0 + t * (0.02 + 0.2 * sp), cyclic=True)
        elif m == "drift":
            s = _stretch(N.fbm(R * cx + t * (0.03 + 0.25 * sp), R * cy + 5.0))
            b = 1.0 - it * 0.5 * N.fbm(2.3 * cx - t * (0.04 + 0.3 * sp) + 40.0, 2.3 * cy + 13.0)
            col = self.pal(s) * b[:, None]
        elif m == "wind":
            base = self.pal(_stretch(N.fbm(1.1 * cx + t * 0.04 * (0.3 + sp), 1.1 * cy + 3.0))) * 0.6
            a = 2 * np.pi * (u - t * (0.03 + 0.25 * sp))              # field rotates clockwise
            g = N.fbm(2.2 * np.cos(a) + 50.0, 2.2 * np.sin(a) + 20.0)
            gust = np.clip((g - 0.52) * 3.4, 0, 1) ** 1.4 * it
            col = base * (1 - 0.35 * gust)[:, None] + self.accent[None, :] * (0.85 * gust)[:, None]
        elif m == "aurora":
            top = np.clip(1.15 - L.y * 1.1, 0.15, 1.0)
            r1 = N.fbm(R * cx + t * (0.02 + 0.12 * sp), R * cy + t * (0.01 + 0.05 * sp))
            band = np.clip((r1 - 0.40) * 2.8, 0, 1)
            hue = _stretch(N.fbm(0.9 * cx - t * (0.015 + 0.06 * sp) + 9.0, 0.9 * cy))
            col = self.pal(hue) * (0.10 + 0.90 * band * top * (0.5 + 0.5 * it))[:, None]
        elif m == "fire":
            fl = N.fbm(2.6 * cx + t * (0.6 + 2.2 * sp), 2.6 * cy - t * (0.9 + 3.0 * sp))
            heat = np.clip(fl * 1.4 - 0.25 + 0.30 * L.y, 0, 1)
            col = self.pal(heat) * (0.30 + 0.70 * heat)[:, None]
        elif m == "candle":
            g = N.fbm(np.full(L.n, t * (1.0 + 3.0 * sp)), sym * 0.6)
            b = 0.72 + 0.55 * (g - 0.5) * (0.4 + it)
            col = self.pal(0.25 + 0.5 * sym) * np.clip(b, 0.3, 1.1)[:, None]
        elif m == "twinkle":
            base = self.pal(_stretch(N.fbm(R * cx + t * 0.02 * (0.3 + sp), R * cy))) * 0.7
            self.spark *= np.exp(-dt * (1.2 + 3.0 * sp))
            born = self.rng.random(L.n) < dt * (0.03 + 0.25 * sp) * (0.3 + it)
            self.spark[born] = 1.0
            s = self.spark[:, None] ** 1.5
            col = base * (1 - 0.4 * s) + self.accent[None, :] * s
        elif m == "rainbow":
            col = srgb_to_linear(hsv_to_rgb(u + t * (0.02 + 0.25 * sp), 1.0, 1.0))
        elif m == "ocean":
            w1 = 0.5 + 0.5 * np.sin(2 * np.pi * (u * 3.0 - t * (0.03 + 0.2 * sp)))
            w2 = N.fbm(R * cx + t * (0.02 + 0.1 * sp), R * cy - t * 0.03)
            col = self.pal(_stretch(0.55 * w1 + 0.45 * w2)) * (0.6 + 0.4 * w2)[:, None]
        else:
            col = self.pal(sym)
        return (np.clip(col, 0, None) * sc["brightness"]).astype(np.float32)
