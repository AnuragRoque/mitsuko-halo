"""Render the MITSUKO Halo app icon (a glowing gradient ring) to halo/assets/halo.ico + halo.png."""
import colorsys
import pathlib

import numpy as np
from PIL import Image

OUT = pathlib.Path(__file__).resolve().parents[1] / "halo" / "assets"


def ring(size=512):
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    c = (size - 1) / 2
    dx, dy = x - c, y - c
    r = np.sqrt(dx * dx + dy * dy) / (size / 2)
    ang = (np.arctan2(dy, dx) / (2 * np.pi) + 0.25) % 1.0
    # hue sweep violet -> blue -> cyan -> pink -> violet
    hues = (0.75 - 0.42 * np.sin(np.pi * ang) ** 2) % 1.0
    rgb = np.zeros((size, size, 3), np.float32)
    flat_h = hues.ravel()
    rgb_flat = np.array([colorsys.hsv_to_rgb(h, 0.78, 1.0) for h in flat_h[:: 1]], np.float32)
    rgb = rgb_flat.reshape(size, size, 3)
    core = np.exp(-((r - 0.70) / 0.085) ** 2)               # the ring
    glow = np.exp(-((r - 0.70) / 0.22) ** 2) * 0.55          # soft halo around it
    inner = np.clip(1 - r / 0.45, 0, 1) ** 2 * 0.10          # faint centre light
    alpha = np.clip(core + glow + inner, 0, 1)
    white = np.clip(core - 0.55, 0, 1) * 0.9                  # hot white rim
    col = np.clip(rgb * (0.35 + 0.65 * core[..., None]) + white[..., None], 0, 1)
    img = np.dstack([col, alpha]) * 255
    return Image.fromarray(img.astype(np.uint8), "RGBA")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    big = ring(512)
    big.resize((256, 256), Image.LANCZOS).save(OUT / "halo.png")
    sizes = [(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    big.resize((256, 256), Image.LANCZOS).save(OUT / "halo.ico", sizes=sizes)
    print("wrote", OUT / "halo.ico", "and halo.png")


if __name__ == "__main__":
    main()
