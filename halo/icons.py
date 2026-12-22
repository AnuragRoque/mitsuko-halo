"""Lucide icons (ISC licence, assets/lucide/) rendered in any colour/size."""
import pathlib

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .config import APP_DIR

ICON_DIR = pathlib.Path(__file__).with_name("assets") / "lucide"
_cache = {}


def _svg(name, color, stroke):
    p = ICON_DIR / f"{name}.svg"
    if not p.exists():
        p = ICON_DIR / "circle-dot.svg"
    text = p.read_text(encoding="utf-8")
    return text.replace('stroke="currentColor"', f'stroke="{color}"').replace('stroke-width="2"', f'stroke-width="{stroke}"')


def pixmap(name, color="#e6e6ee", size=18, dpr=2.0, stroke=2.0):
    key = (name, color, size, dpr, stroke)
    pm = _cache.get(key)
    if pm is None:
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.fill(Qt.transparent)
        r = QSvgRenderer(QByteArray(_svg(name, color, stroke).encode()))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r.render(p, QRectF(0, 0, size * dpr, size * dpr))
        p.end()
        pm.setDevicePixelRatio(dpr)
        _cache[key] = pm
    return pm


def icon(name, color="#e6e6ee", size=18, stroke=2.0):
    return QIcon(pixmap(name, color, size, 2.0, stroke))


def png_path(name, color, size=14, stroke=2.5):
    """Icon as a PNG file (for stylesheet image: url(...))."""
    out = APP_DIR / "cache" / f"{name}_{color.strip('#')}_{size}.png"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        pixmap(name, color, size, 1.0, stroke).toImage().save(str(out))
    return str(out).replace("\\", "/")
