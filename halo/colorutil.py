"""Colour helpers. Internally Halo works in linear light (0..1 floats)."""
import math
import re

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)

_v = np.arange(256, dtype=np.float64) / 255.0
SRGB_TO_LIN = np.where(_v <= 0.04045, _v / 12.92, ((_v + 0.055) / 1.055) ** 2.4).astype(np.float32)

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def srgb_to_linear(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, np.float32), 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055).astype(np.float32)


def is_hex(s):
    return isinstance(s, str) and bool(_HEX_RE.match(s.strip()))


def hex_to_rgb(h):
    """'#ff8800' -> (1.0, 0.53, 0.0) in sRGB 0..1."""
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#" + "".join(f"{int(round(max(0, min(1, v)) * 255)):02x}" for v in rgb)


def kelvin_to_rgb(k):
    """Colour temperature -> sRGB 0..1 (Tanner Helland approximation)."""
    t = max(1000, min(40000, k)) / 100.0
    if t <= 66:
        r = 255.0
        g = 99.4708025861 * math.log(t) - 161.1195681661
    else:
        r = 329.698727446 * (t - 60) ** -0.1332047592
        g = 288.1221695283 * (t - 60) ** -0.0755148492
    if t >= 66:
        b = 255.0
    elif t <= 19:
        b = 0.0
    else:
        b = 138.5177312231 * math.log(t - 10) - 305.0447927307
    return tuple(max(0.0, min(255.0, v)) / 255.0 for v in (r, g, b))


def hsv_to_rgb(h, s, v):
    """Vectorised HSV -> sRGB, all inputs broadcastable arrays in 0..1."""
    h = np.asarray(h, np.float32) % 1.0
    s = np.broadcast_to(np.asarray(s, np.float32), h.shape)
    v = np.broadcast_to(np.asarray(v, np.float32), h.shape)
    i = np.floor(h * 6).astype(np.int32) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.stack([r, g, b], axis=-1).astype(np.float32)


def saturate(lin, amount):
    lum = (lin @ LUMA)[..., None]
    return np.clip(lum + (lin - lum) * amount, 0.0, None)


def warmth_gains(w):
    """w in -1..1 (positive = warmer). Linear-light RGB gains, max 1."""
    w = max(-1.0, min(1.0, float(w)))
    if w >= 0:
        g = np.array([1.0, 1.0 - 0.18 * w, 1.0 - 0.55 * w], np.float32)
    else:
        g = np.array([1.0 + 0.45 * w, 1.0 + 0.12 * w, 1.0], np.float32)
    return g / g.max()


COLOR_NAMES = {
    "red": "#ff0000", "crimson": "#dc143c", "maroon": "#800000", "rose": "#ff2a6d",
    "pink": "#ff4fa3", "hot pink": "#ff1f8e", "magenta": "#ff00ff", "fuchsia": "#ff00ff",
    "purple": "#8a2be2", "violet": "#9b30ff", "lavender": "#b57edc", "indigo": "#4b0082",
    "blue": "#0040ff", "navy": "#001a66", "royal blue": "#2146ff", "sky blue": "#5ec8ff",
    "light blue": "#7fc8ff", "ice blue": "#bfe9ff", "cyan": "#00ffff", "aqua": "#00ffd5",
    "teal": "#00a6a6", "turquoise": "#1fe0c8", "mint": "#5dffb0", "green": "#00ff2a",
    "emerald": "#00c060", "lime": "#9dff00", "olive": "#6b8e23", "yellow": "#ffe600",
    "gold": "#ffb300", "amber": "#ff9000", "orange": "#ff6a00", "peach": "#ff9e6b",
    "coral": "#ff6050", "salmon": "#ff7a66", "white": "#ffffff", "warm white": "#ffb46b",
    "cool white": "#e8f0ff", "daylight": "#fff1e0", "neutral white": "#ffd9b0",
    # Hindi / Hinglish
    "lal": "#ff0000", "laal": "#ff0000", "neela": "#0040ff", "nila": "#0040ff",
    "hara": "#00ff2a", "peela": "#ffe600", "pila": "#ffe600", "gulabi": "#ff4fa3",
    "safed": "#ffffff", "narangi": "#ff6a00", "baingani": "#8a2be2", "kesari": "#ff7a00",
    "aasmani": "#5ec8ff", "sunehra": "#ffb300",
}
