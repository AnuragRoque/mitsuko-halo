"""Reusable UI pieces: animated buttons, exclusive groups, stepper, cards, theme previews, background."""
import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPen, QRadialGradient)
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QLayout, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget)

from .icons import icon, pixmap

CURRENT = {"t": None}          # active theme tokens (set by the Studio)


def tok(key, default=None):
    t = CURRENT["t"] or {}
    return t.get(key, default)


def icon_color(c):
    """Colourful icons, except in the monochrome theme."""
    return tok("text", "#e6e6ee") if tok("id") == "mono" or not c else c


def label(text, name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def page_scroll(inner):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    inner.setObjectName("page")
    sa.setWidget(inner)
    sa.viewport().setObjectName("qt_scrollarea_viewport")
    return sa


# ---------------------------------------------------------------- buttons
class FxButton(QPushButton):
    """QPushButton with a smooth hover fade, a visible press dip and a glow when checked."""
    RADIUS = {"chip": 15, "tile": 12, "power": 14}

    def __init__(self, text="", icon_name=None, color=None, kind=None, checkable=False, tooltip=None):
        super().__init__(text)
        if kind:
            self.setObjectName(kind)
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        self._icon_name, self._icon_col = icon_name, color
        self._hover = self._press = 0.0
        self._ah = QVariantAnimation(self)
        self._ah.setDuration(120)
        self._ah.valueChanged.connect(self._set_hover)
        self._ap = QVariantAnimation(self)
        self._ap.valueChanged.connect(self._set_press)
        self._busy = None
        self.toggled.connect(self._on_toggle)
        self.refresh_icon()

    def refresh_icon(self):
        if not self._icon_name:
            return
        col = tok("accent_text", "#ffffff") if self.isChecked() else icon_color(self._icon_col)
        self.setIcon(icon(self._icon_name, col, 18))
        self.setIconSize(QSize(18, 18))

    def _set_hover(self, v):
        self._hover = float(v)
        self.update()

    def _set_press(self, v):
        self._press = float(v)
        self.update()

    def _anim(self, a, end, ms):
        a.stop()
        a.setDuration(ms)
        a.setStartValue(self._hover if a is self._ah else self._press)
        a.setEndValue(float(end))
        a.start()

    def enterEvent(self, e):
        self._anim(self._ah, 1.0, 120)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim(self._ah, 0.0, 160)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._anim(self._ap, 1.0, 60)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._anim(self._ap, 0.0, 220)
        super().mouseReleaseEvent(e)

    def _on_toggle(self, on):
        if on and tok("id") != "mono":
            eff = QGraphicsDropShadowEffect(self)
            c = QColor(tok("accent", "#8b7bff"))
            c.setAlpha(190)
            eff.setColor(c)
            eff.setBlurRadius(26)
            eff.setOffset(0, 0)
            self.setGraphicsEffect(eff)
        else:
            self.setGraphicsEffect(None)
        self.refresh_icon()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._hover < 0.01 and self._press < 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = self.RADIUS.get(self.objectName(), 10)
        light = (255, 255, 255) if tok("dark", True) else (0, 0, 0)
        p.setBrush(QColor(*light, int(20 * self._hover)))
        p.drawRoundedRect(r, rad, rad)
        if self._press > 0.01:
            p.setBrush(QColor(0, 0, 0, int(60 * self._press)))
            p.drawRoundedRect(r, rad, rad)
        p.end()

    def set_busy(self, text):
        if self._busy is None:
            self._busy = self.text()
        self.setText(text)
        self.setEnabled(False)

    def done(self):
        if self._busy is not None:
            self.setText(self._busy)
            self._busy = None
        self.setEnabled(True)


class Group:
    """Exclusive set of checkable buttons whose state mirrors the engine (set_active)."""

    def __init__(self, on_pick=None):
        self.qg = QButtonGroup()
        self.qg.setExclusive(True)
        self.buttons = {}
        self.on_pick = on_pick

    def add(self, key, btn):
        btn.setCheckable(True)
        self.qg.addButton(btn)
        self.buttons[key] = btn
        btn.clicked.connect(lambda *_, k=key: self.on_pick and self.on_pick(k))
        return btn

    def set_active(self, key):
        b = self.buttons.get(key)
        if b is not None:
            if not b.isChecked():
                b.setChecked(True)
            return
        if self.qg.checkedButton() is not None:
            self.qg.setExclusive(False)
            for x in self.buttons.values():
                x.setChecked(False)
            self.qg.setExclusive(True)


class Stepper(QWidget):
    valueChanged = Signal(int)

    def __init__(self, lo, hi, value):
        super().__init__()
        self.lo, self.hi, self.v = lo, hi, value
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.minus = FxButton("", "minus", kind="chip")
        self.plus = FxButton("", "plus", kind="chip")
        self.val = QLabel(str(value))
        self.val.setAlignment(Qt.AlignCenter)
        self.val.setFixedWidth(34)
        self.val.setObjectName("h3")
        h.addWidget(self.minus)
        h.addWidget(self.val)
        h.addWidget(self.plus)
        self.minus.clicked.connect(lambda: self.setValue(self.v - 1, True))
        self.plus.clicked.connect(lambda: self.setValue(self.v + 1, True))

    def value(self):
        return self.v

    def setValue(self, v, emit=False):
        v = max(self.lo, min(self.hi, int(v)))
        changed = v != self.v
        self.v = v
        self.val.setText(str(v))
        self.minus.setEnabled(v > self.lo)
        self.plus.setEnabled(v < self.hi)
        if emit and changed:
            self.valueChanged.emit(v)


class Card(QFrame):
    def __init__(self, title=None, icon_name=None, color=None, desc=None):
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)
        self._icon = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(10)
            if icon_name:
                self._icon = QLabel()
                self._icon_spec = (icon_name, color)
                self.refresh_icon()
                row.addWidget(self._icon)
            row.addWidget(label(title, "h3"))
            row.addStretch(1)
            self.header = row
            v.addLayout(row)
            if desc:
                v.addWidget(label(desc, "muted", wrap=True))
        self.body = v

    def refresh_icon(self):
        if self._icon is not None:
            name, col = self._icon_spec
            self._icon.setPixmap(pixmap(name, icon_color(col), 20))


class Slider(QWidget):
    """Labelled slider working in float units."""

    def __init__(self, text, lo, hi, value, on_change, fmt=lambda v: f"{v:.2f}", step=0.01, name_w=170):
        super().__init__()
        self.lo, self.step, self.fmt, self.on_change = lo, step, fmt, on_change
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        self.name = QLabel(text)
        self.name.setFixedWidth(name_w)
        self.s = QSlider(Qt.Horizontal)
        self.s.setRange(0, int(round((hi - lo) / step)))
        self.val = QLabel()
        self.val.setFixedWidth(56)
        self.val.setObjectName("muted")
        lay.addWidget(self.name)
        lay.addWidget(self.s, 1)
        lay.addWidget(self.val)
        self.set(value)
        self.s.valueChanged.connect(self._moved)

    def value(self):
        return self.lo + self.s.value() * self.step

    def set(self, v):
        self.s.blockSignals(True)
        self.s.setValue(int(round((float(v) - self.lo) / self.step)))
        self.s.blockSignals(False)
        self.val.setText(self.fmt(self.value()))

    def _moved(self, _):
        self.val.setText(self.fmt(self.value()))
        self.on_change(self.value())


def pct(v):
    return f"{round(v * 100)}%"


class Swatch(QPushButton):
    def __init__(self, hex_color, on_pick, on_remove=None, size=34):
        super().__init__()
        self.hex = hex_color
        self.on_pick, self.on_remove = on_pick, on_remove
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._paint()
        self.clicked.connect(self._choose)
        if on_remove:
            self.setContextMenuPolicy(Qt.CustomContextMenu)
            self.customContextMenuRequested.connect(lambda *_: on_remove(self))
            self.setToolTip("Click to change · right-click to remove")

    def _paint(self):
        self.setStyleSheet(f"QPushButton {{ background: {self.hex}; border: 2px solid rgba(255,255,255,40); border-radius: 10px; }}"
                           f"QPushButton:hover {{ border-color: rgba(255,255,255,140); }}")

    def set_hex(self, h):
        self.hex = h
        self._paint()

    def _choose(self):
        c = QColorDialog.getColor(QColor(self.hex), self, "Pick a colour")
        if c.isValid():
            self.set_hex(c.name())
            self.on_pick(self, c.name())


class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _do(self, rect, test):
        x, y, line_h, sp = rect.x(), rect.y(), 0, self.spacing()
        for it in self._items:
            s = it.sizeHint()
            nx = x + s.width() + sp
            if nx - sp > rect.right() and line_h > 0:
                x, y = rect.x(), y + line_h + sp
                nx, line_h = x + s.width() + sp, 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), s))
            x, line_h = nx, max(line_h, s.height())
        return y + line_h - rect.y()

    def clear(self):
        while self._items:
            w = self._items.pop().widget()
            if w:
                w.deleteLater()


# ---------------------------------------------------------------- theme preview card
class ThemeCard(QPushButton):
    def __init__(self, t):
        super().__init__()
        self.t = t
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(168, 124)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, _):
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, self.width() - 8, 86)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["bg"]))
        p.drawRoundedRect(r, 12, 12)
        p.save()
        p.setClipRect(r)
        for i, c in enumerate(t.get("blobs", [])[:3]):
            g = QRadialGradient(QPointF(r.x() + 30 + i * 52, r.y() + 30 + (i % 2) * 34), 46)
            col = QColor(c)
            col.setAlpha(120)
            g.setColorAt(0, col)
            col.setAlpha(0)
            g.setColorAt(1, col)
            p.setBrush(g)
            p.drawEllipse(QPointF(r.x() + 30 + i * 52, r.y() + 30 + (i % 2) * 34), 46, 46)
        if t["painter"] == "mica":
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor(t["accent"]).lighter(170) if not t["dark"] else QColor("#2b2b38"))
            g.setColorAt(1, QColor(t["bg"]))
            p.setBrush(g)
            p.drawRoundedRect(r, 12, 12)
        p.restore()
        sc = t["side"]
        p.setBrush(QColor(sc[0], sc[1], sc[2], min(255, sc[3] + 30)))
        p.drawRoundedRect(QRectF(r.x(), r.y(), 34, r.height()), 12, 12)
        su = t["surface"]
        p.setBrush(QColor(su[0], su[1], su[2], min(255, su[3] + 30)))
        p.drawRoundedRect(QRectF(r.x() + 44, r.y() + 12, r.width() - 56, 30), 7, 7)
        p.drawRoundedRect(QRectF(r.x() + 44, r.y() + 48, (r.width() - 62) / 2, 26), 7, 7)
        p.setBrush(QColor(t["accent"]))
        p.drawRoundedRect(QRectF(r.x() + 50 + (r.width() - 62) / 2, r.y() + 48, (r.width() - 62) / 2, 26), 7, 7)
        p.setBrush(QColor(t["text"]))
        p.drawRoundedRect(QRectF(r.x() + 52, r.y() + 22, 50, 6), 3, 3)
        if self.isChecked():
            p.setPen(QPen(QColor(tok("accent", t["accent"])), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 13, 13)
        elif self.underMouse():
            p.setPen(QPen(QColor(255, 255, 255, 90), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 13, 13)
        p.setPen(QColor(tok("text", "#eee")))
        f = p.font()
        f.setPointSize(10)
        f.setBold(self.isChecked())
        p.setFont(f)
        p.drawText(QRectF(0, 94, self.width(), 26), Qt.AlignCenter, t["name"])
        p.end()


# ---------------------------------------------------------------- animated background
class RootBackground(QWidget):
    """Window background painted from the theme. Blobs drift slowly; drawn at low resolution and scaled up,
    and only animated while the window is visible and focused (tiny CPU use)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.t = None
        self.animate = True
        self.tint = None
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)
        self._timer.start(125)

    def set_theme(self, t, animate=True):
        self.t, self.animate = t, animate
        self.update()

    def _step(self):
        w = self.window()
        if self.animate and self.t and self.t["painter"] in ("blobs", "neon") and w.isVisible() and w.isActiveWindow():
            self._phase += 0.125
            self.update()

    def paintEvent(self, _):
        t = self.t
        if not t:
            return
        p = QPainter(self)
        w, h = self.width(), self.height()
        if t["painter"] == "mica":
            c = QColor(t["bg"])
            if getattr(self, "mica", False):
                c.setAlpha(70 if t["dark"] else 90)             # let the Mica backdrop show through
            p.fillRect(self.rect(), c)
            p.end()
            return
        p.fillRect(self.rect(), QColor(t["bg"]))
        if t["painter"] in ("blobs", "neon") and t.get("blobs"):
            sw, sh = max(8, w // 8), max(8, h // 8)
            img = QImage(sw, sh, QImage.Format_ARGB32_Premultiplied)
            img.fill(0)
            q = QPainter(img)
            q.setRenderHint(QPainter.Antialiasing)
            ph = self._phase
            cols = list(t["blobs"])
            if self.tint:
                cols[0] = self.tint
            for i, c in enumerate(cols):
                cx = sw * (0.5 + 0.38 * math.sin(ph * 0.05 * (1 + 0.3 * i) + i * 1.7))
                cy = sh * (0.5 + 0.34 * math.cos(ph * 0.04 * (1 + 0.2 * i) + i * 2.3))
                rad = max(sw, sh) * (0.42 + 0.08 * math.sin(ph * 0.07 + i))
                g = QRadialGradient(QPointF(cx, cy), rad)
                col = QColor(c)
                col.setAlpha(70 if t["painter"] == "blobs" else 45)
                g.setColorAt(0, col)
                col.setAlpha(0)
                g.setColorAt(1, col)
                q.setPen(Qt.NoPen)
                q.setBrush(g)
                q.drawEllipse(QPointF(cx, cy), rad, rad)
            q.end()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(self.rect(), img)
        p.setRenderHint(QPainter.Antialiasing)
        if t["painter"] == "neon":                              # neon edge lines + faint grid
            for y, c in ((1, t["accent"]), (h - 2, t["blobs"][1] if len(t["blobs"]) > 1 else t["accent"])):
                g = QLinearGradient(0, 0, w, 0)
                col = QColor(c)
                col.setAlpha(0)
                g.setColorAt(0, col)
                col.setAlpha(200)
                g.setColorAt(0.5, col)
                col.setAlpha(0)
                g.setColorAt(1, col)
                p.setPen(QPen(g, 2))
                p.drawLine(0, y, w, y)
            p.setPen(QPen(QColor(255, 255, 255, 8), 1))
            for x in range(0, w, 56):
                p.drawLine(x, 0, x, h)
            for y in range(0, h, 56):
                p.drawLine(0, y, w, y)
        if t["painter"] == "blobs":                             # Halo ring watermark
            cx, cy, rr = w - 150, h - 130, 210
            g = QConicalGradient(QPointF(cx, cy), self._phase * 2)
            for k, c in enumerate(t["blobs"] + t["blobs"][:1]):
                col = QColor(c)
                col.setAlpha(34)
                g.setColorAt(k / len(t["blobs"]), col)
            p.setPen(QPen(g, 22))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
        p.end()
