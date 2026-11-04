"""Halo Studio - the main window: live preview, scene library, custom scene editor, settings."""
import os
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLayout, QLineEdit, QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import scenes as scenelib
from .colorutil import hex_to_rgb, rgb_to_hex
from .config import APP_DIR
from .effects import DIRECTIONS, MOTION_INFO, MOTIONS, OVERLAYS, Palette, SceneMode, normalize_scene
from .music import MUSIC_STYLES

STYLE = """
QWidget#root, QStackedWidget, QScrollArea, QWidget#page { background: #121218; }
QWidget { color: #e6e6ee; font-family: 'Segoe UI'; font-size: 13px; }
QListWidget#side { background: #17171f; border: none; padding-top: 10px; font-size: 14px; }
QListWidget#side::item { padding: 10px 14px; border-radius: 9px; margin: 2px 8px; }
QListWidget#side::item:selected { background: #2a2a3c; color: #ffffff; }
QLabel#h1 { font-size: 21px; font-weight: 600; }
QLabel#h2 { font-size: 15px; font-weight: 600; padding-top: 8px; }
QLabel#muted { color: #8b8b98; }
QPushButton { background: #23232f; border: 1px solid #34344a; border-radius: 9px; padding: 7px 13px; }
QPushButton:hover { background: #2d2d3e; }
QPushButton:checked { background: #4b3fd6; border-color: #7062ff; color: white; }
QPushButton#primary { background: #5b4be0; border-color: #7a6bff; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #6857f0; }
QPushButton#danger { background: #3a1d24; border-color: #6b2d3a; }
QPushButton#power { font-size: 16px; font-weight: 600; padding: 12px 18px; border-radius: 12px; }
QLineEdit, QComboBox, QSpinBox { background: #1c1c27; border: 1px solid #34344a; border-radius: 8px; padding: 6px 8px; }
QComboBox QAbstractItemView { background: #1c1c27; selection-background-color: #4b3fd6; }
QSlider::groove:horizontal { height: 6px; background: #2a2a38; border-radius: 3px; }
QSlider::handle:horizontal { background: #9b8cff; width: 16px; margin: -6px 0; border-radius: 8px; }
QSlider::sub-page:horizontal { background: #5b4be0; border-radius: 3px; }
QListWidget#grid { background: transparent; border: none; }
QListWidget#grid::item { border-radius: 10px; padding: 4px; color: #d8d8e2; }
QListWidget#grid::item:selected { background: #262636; }
QListWidget#grid::item:hover { background: #1f1f2c; }
QFrame#card { background: #181822; border: 1px solid #262636; border-radius: 12px; }
QCheckBox { spacing: 8px; }
QMenu { background: #1c1c27; border: 1px solid #34344a; }
QMenu::item:selected { background: #4b3fd6; }
"""


# ---------------------------------------------------------------- small helpers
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


def label(text, name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


class Slider(QWidget):
    """Labelled slider working in float units."""

    def __init__(self, text, lo, hi, value, on_change, fmt=lambda v: f"{v:.2f}", step=0.01):
        super().__init__()
        self.lo, self.step, self.fmt, self.on_change = lo, step, fmt, on_change
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        self.name = QLabel(text)
        self.name.setFixedWidth(150)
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
        self._paint()
        self.clicked.connect(self._choose)
        if on_remove:
            self.setContextMenuPolicy(Qt.CustomContextMenu)
            self.customContextMenuRequested.connect(lambda *_: on_remove(self))
            self.setToolTip("Click to change · right-click to remove")

    def _paint(self):
        self.setStyleSheet(f"background: {self.hex}; border: 2px solid #3a3a50; border-radius: 9px;")

    def set_hex(self, h):
        self.hex = h
        self._paint()

    def _choose(self):
        c = QColorDialog.getColor(QColor(self.hex), self, "Pick a colour")
        if c.isValid():
            self.set_hex(c.name())
            self.on_pick(self, c.name())


def scene_pixmap(sc, w=136, h=76):
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), 10, 10)
    p.setClipPath(path)
    kind = sc.get("type", "dynamic")
    pal = sc.get("leds") or sc.get("palette") or {"screen": ["#1d2b64", "#6a3093", "#ff7e5f"],
                                                   "music": ["#ff0055", "#ffd000", "#00e0ff"]}.get(kind, ["#444455"])
    if len(pal) > 12:
        pal = pal[:: max(1, len(pal) // 12)]
    grad = QLinearGradient(0, 0, w, 0)
    for i, c in enumerate(pal):
        grad.setColorAt(i / (len(pal) - 1) if len(pal) > 1 else 0.0, QColor(c))
    p.fillRect(0, 0, w, h, grad)
    shade = QLinearGradient(0, h * 0.45, 0, h)
    shade.setColorAt(0, QColor(0, 0, 0, 0))
    shade.setColorAt(1, QColor(0, 0, 0, 150))
    p.fillRect(0, 0, w, h, shade)
    p.setPen(QColor(255, 255, 255, 220))
    f = p.font()
    f.setPointSize(8)
    p.setFont(f)
    cap = {"screen": "screen sync", "music": "music · " + sc.get("style", "")}.get(kind, sc.get("motion", ""))
    if sc.get("overlay", "none") not in ("none", None) and kind == "dynamic":
        cap += " + " + sc["overlay"]
    p.drawText(QRectF(8, h - 20, w - 12, 16), Qt.AlignLeft | Qt.AlignVCenter, cap)
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 35), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)
    p.end()
    return pm


# ---------------------------------------------------------------- live LED preview
class LedPreview(QWidget):
    led_pressed = Signal(int)

    def __init__(self, layout, source):
        super().__init__()
        self.L = layout
        self.source = source
        self.paint_mode = False
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(290)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(33)

    def _geom(self):
        w, h, m = self.width(), self.height(), 34
        mw = min(w - 2 * m, (h - 2 * m) * 16 / 9)
        mh = mw * 9 / 16
        return (w - mw) / 2, (h - mh) / 2 - 4, mw, mh

    def _points(self):
        x0, y0, mw, mh = self._geom()
        L, off = self.L, 13
        px = x0 + L.x * mw
        py = y0 + L.y * mh
        px = np.where(L.side == "left", x0 - off, np.where(L.side == "right", x0 + mw + off, px))
        py = np.where(L.side == "top", y0 - off, np.where(L.side == "bottom", y0 + mh + off, py))
        return px, py

    def paintEvent(self, _):
        try:
            cols = np.asarray(self.source(), np.uint8)
        except Exception:
            cols = np.zeros((self.L.n, 3), np.uint8)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x0, y0, mw, mh = self._geom()
        px, py = self._points()
        for i in range(self.L.n):                                  # glow
            r, g, b = (int(v) for v in cols[i])
            if max(r, g, b) > 4:
                gr = QRadialGradient(QPointF(px[i], py[i]), 24)
                gr.setColorAt(0, QColor(r, g, b, 140))
                gr.setColorAt(1, QColor(r, g, b, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(gr)
                p.drawEllipse(QPointF(px[i], py[i]), 24, 24)
        p.setPen(QPen(QColor(64, 64, 80), 2))                      # monitor
        p.setBrush(QColor(9, 9, 13))
        p.drawRoundedRect(QRectF(x0, y0, mw, mh), 8, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(40, 40, 52))
        p.drawRoundedRect(QRectF(x0 + mw / 2 - 26, y0 + mh + 2, 52, 9), 3, 3)
        for i in range(self.L.n):                                  # LEDs
            r, g, b = (int(v) for v in cols[i])
            on = max(r, g, b) > 4
            p.setBrush(QColor(r, g, b) if on else QColor(38, 38, 48))
            p.setPen(QPen(QColor(255, 255, 255, 60 if on else 25), 1))
            p.drawEllipse(QPointF(px[i], py[i]), 4.6, 4.6)
        p.setPen(QColor(140, 140, 160))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        p.drawText(QPointF(px[0] - 34, py[0] + 4), "LED 1")
        if self.paint_mode:
            p.drawText(QRectF(x0, y0, mw, mh), Qt.AlignCenter, "Paint mode: click or drag on the LEDs")
        p.end()

    def _hit(self, pos):
        px, py = self._points()
        d = (px - pos.x()) ** 2 + (py - pos.y()) ** 2
        i = int(np.argmin(d))
        if d[i] < 15 ** 2:
            self.led_pressed.emit(i)

    def mousePressEvent(self, e):
        if self.paint_mode:
            self._hit(e.position())

    def mouseMoveEvent(self, e):
        if self.paint_mode and e.buttons():
            self._hit(e.position())


# ---------------------------------------------------------------- scene grid
class SceneGrid(QListWidget):
    picked = Signal(str)
    menu_requested = Signal(str, QPoint)

    def __init__(self):
        super().__init__()
        self.setObjectName("grid")
        self.setViewMode(QListView.IconMode)
        self.setIconSize(QSize(136, 76))
        self.setGridSize(QSize(152, 112))
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setSpacing(4)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.itemClicked.connect(lambda it: self.picked.emit(it.data(Qt.UserRole)))
        self.customContextMenuRequested.connect(self._menu)
        self._icons = {}

    def set_scenes(self, items):
        self.clear()
        for key, sc in items:
            sig = (key, str(sc.get("palette")), sc.get("motion"), str(sc.get("leds"))[:60])
            pm = self._icons.get(sig)
            if pm is None:
                pm = self._icons[sig] = scene_pixmap(sc)
            it = QListWidgetItem(pm, sc.get("title", key))
            it.setData(Qt.UserRole, key)
            it.setToolTip(f"{sc.get('title', key)} · {sc.get('category', '')}")
            self.addItem(it)

    def _menu(self, pos):
        it = self.itemAt(pos)
        if it:
            self.menu_requested.emit(it.data(Qt.UserRole), self.mapToGlobal(pos))


class _Sig(QObject):
    text = Signal(str)


def page_scroll(inner):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    inner.setObjectName("page")
    sa.setWidget(inner)
    return sa


# ---------------------------------------------------------------- pages
class HomePage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        eng = st.engine
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        top = QHBoxLayout()
        top.addWidget(label("Halo", "h1"))
        top.addStretch(1)
        self.status = label("", "muted")
        top.addWidget(self.status)
        v.addLayout(top)
        row = QHBoxLayout()
        self.power = QPushButton("● Lights on")
        self.power.setObjectName("power")
        self.power.setCheckable(True)
        self.power.clicked.connect(lambda on: st.ctrl.apply([{"power": on}]))
        row.addWidget(self.power)
        self.now = label("", "h2")
        row.addWidget(self.now, 1)
        v.addLayout(row)
        self.bright = Slider("Brightness", 0.02, 1.0, eng.look["brightness"],
                             lambda x: st.ctrl.apply([{"brightness": x, "preview": True}]), pct)
        v.addWidget(self.bright)
        v.addWidget(label("Quick", "h2"))
        grid = QGridLayout()
        quick = [("Screen sync", "screen"), ("Movie", "movie"), ("Gaming", "gaming"), ("Music", "music"),
                 ("Warm", "warm"), ("Study", "study"), ("Coding", "coding"), ("Chase", "chase"),
                 ("Scanner", "scanner"), ("Fairy lights", "fairy lights"), ("Diwali", "diwali"), ("Surprise me", None)]
        for i, (t, key) in enumerate(quick):
            b = QPushButton(t)
            b.setMinimumHeight(40)
            b.clicked.connect(lambda *_, k=key: st.ctrl.apply([{"scene": k}] if k else [{"random": True}]))
            grid.addWidget(b, i // 4, i % 4)
        v.addLayout(grid)
        v.addWidget(label("Command", "h2"))
        self.cmd = QLineEdit()
        self.cmd.setPlaceholderText("Type anything: warm 40% · red chase · others off · rainy night in tokyo (AI)")
        self.cmd.returnPressed.connect(self._run)
        v.addWidget(self.cmd)
        self.result = label("", "muted")
        v.addWidget(self.result)
        self._sig = _Sig()
        self._sig.text.connect(self.result.setText)
        v.addStretch(1)

    def _run(self):
        text = self.cmd.text().strip()
        if not text:
            return
        self.result.setText("Working…")

        def work():
            ok, lab = self.st.ctrl.run_text(text)
            self._sig.text.emit(("✓ " if ok else "⚠ ") + lab)

        threading.Thread(target=work, daemon=True).start()

    def tick(self, s):
        self.power.blockSignals(True)
        self.power.setChecked(s["power"])
        self.power.setText("● Lights on" if s["power"] else "○ Lights off")
        self.power.blockSignals(False)
        self.now.setText(f"Now: {s['scene_title'] or '-'}")
        if not self.bright.s.isSliderDown():
            self.bright.set(s["brightness"])
        cap = s.get("capture") or {}
        dev = {"connected": f"strip on {s['port']}", "busy": "strip busy (Ambit open?)"}.get(s["device"], "strip not found")
        self.status.setText(f"{dev} · {s['fps']:.0f} updates/s" + (f" · capture on {cap.get('adapter')}" if cap.get("running") else ""))


class ScenesPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        self.cat = "All"
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 12)
        top = QHBoxLayout()
        top.addWidget(label("Scenes", "h1"))
        top.addStretch(1)
        self.count = label("", "muted")
        top.addWidget(self.count)
        v.addLayout(top)
        v.addWidget(label("Halo's scenes plus everything Ambit had (98 scenes, 42 colour cards, 6 music presets). "
                          "Click to play · right-click to edit a copy.", "muted", wrap=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter scenes…")
        self.search.textChanged.connect(self.refresh)
        v.addWidget(self.search)
        chips = QWidget()
        self.flow = FlowLayout(chips, 6)
        v.addWidget(chips)
        self.chip_buttons = {}
        for c in ["All"] + scenelib.categories(st.engine.scenes):
            b = QPushButton(c)
            b.setCheckable(True)
            b.setChecked(c == "All")
            b.clicked.connect(lambda *_, c=c: self._set_cat(c))
            self.flow.addWidget(b)
            self.chip_buttons[c] = b
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: st.ctrl.apply([{"scene": k}]))
        self.grid.menu_requested.connect(self._menu)
        v.addWidget(self.grid, 1)
        self.refresh()

    def _set_cat(self, c):
        self.cat = c
        for k, b in self.chip_buttons.items():
            b.setChecked(k == c)
        self.refresh()

    def refresh(self):
        q = self.search.text().strip().lower()
        items = []
        for key, sc in self.st.engine.scenes.items():
            if sc.get("source") == "custom":
                continue
            if self.cat != "All" and sc.get("category") != self.cat:
                continue
            if q and q not in sc.get("title", "").lower() and not any(q in t for t in sc.get("tags", [])):
                continue
            items.append((key, sc))
        order = {c: i for i, c in enumerate(scenelib.CATEGORY_ORDER)}
        items.sort(key=lambda kv: (order.get(kv[1].get("category"), 99), kv[1].get("source") != "halo",
                                   kv[1].get("title", "")))
        self.grid.set_scenes(items)
        self.count.setText(f"{len(items)} scenes")

    def _menu(self, key, pos):
        sc = self.st.engine.scenes.get(key, {})
        m = QMenu(self)
        m.addAction("Play").triggered.connect(lambda: self.st.ctrl.apply([{"scene": key}]))
        if sc.get("type", "dynamic") == "dynamic":
            m.addAction("Edit a copy in Create").triggered.connect(lambda: self.st.edit(sc, None))
        m.exec(pos)


class CustomPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 12)
        top = QHBoxLayout()
        top.addWidget(label("Custom", "h1"))
        top.addStretch(1)
        new = QPushButton("+ New scene")
        new.setObjectName("primary")
        new.clicked.connect(lambda: st.edit(None, None))
        top.addWidget(new)
        folder = QPushButton("Open folder")
        folder.clicked.connect(lambda: os.startfile(str(scenelib.CUSTOM_DIR)))
        top.addWidget(folder)
        v.addLayout(top)
        v.addWidget(label(f"Your scenes and the ones the AI made. Saved as files in {scenelib.CUSTOM_DIR}. "
                          "Click to play · right-click to edit, duplicate or delete.", "muted", wrap=True))
        self.empty = label("No custom scenes yet. Make one in Create, or ask the AI in the command bar.", "muted")
        v.addWidget(self.empty)
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: st.ctrl.apply([{"scene": k}]))
        self.grid.itemDoubleClicked.connect(lambda it: self._edit(it.data(Qt.UserRole)))
        self.grid.menu_requested.connect(self._menu)
        v.addWidget(self.grid, 1)
        self.refresh()

    def refresh(self):
        items = [(k, sc) for k, sc in self.st.engine.scenes.items() if sc.get("source") == "custom"]
        items.sort(key=lambda kv: kv[1].get("title", "").lower())
        self.grid.set_scenes(items)
        self.empty.setVisible(not items)

    def _edit(self, key):
        sc = self.st.engine.scenes.get(key)
        if sc and sc.get("type", "dynamic") == "dynamic":
            self.st.edit(sc, key)

    def _menu(self, key, pos):
        sc = self.st.engine.scenes.get(key, {})
        m = QMenu(self)
        m.addAction("Play").triggered.connect(lambda: self.st.ctrl.apply([{"scene": key}]))
        m.addAction("Edit").triggered.connect(lambda: self._edit(key))
        m.addAction("Duplicate").triggered.connect(lambda: self._dup(sc))
        m.addSeparator()
        m.addAction("Delete").triggered.connect(lambda: self._delete(key, sc))
        m.exec(pos)

    def _dup(self, sc):
        scenelib.save_custom(dict(sc, title=sc.get("title", "scene") + " copy"))
        self.st.engine.reload_scenes()
        self.refresh()

    def _delete(self, key, sc):
        if QMessageBox.question(self, "Delete scene", f"Delete “{sc.get('title', key)}”?") == QMessageBox.Yes:
            self.st.ctrl.apply([{"delete_scene": key}])
            self.refresh()


class EditorPage(QWidget):
    NEW = {"title": "My scene", "palette": ["#ff6a00", "#ffd000"], "motion": "comet", "speed": 0.45,
           "tail": 0.35, "background": 0.0, "brightness": 0.9}

    def __init__(self, st):
        super().__init__()
        self.st = st
        self.key = None
        self.sd = normalize_scene(self.NEW)
        self.brush = "#ff3d00"
        self._loading = False
        self._push_timer = QTimer(self)
        self._push_timer.setSingleShot(True)
        self._push_timer.timeout.connect(self._push)
        self.local = SceneMode(self.sd, st.engine.layout)
        self._t_last = time.perf_counter()

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        top = QHBoxLayout()
        self.heading = label("Create", "h1")
        top.addWidget(self.heading)
        top.addStretch(1)
        self.live = QCheckBox("Show on the strip while editing")
        self.live.setChecked(True)
        self.live.toggled.connect(lambda *_: self._changed())
        top.addWidget(self.live)
        v.addLayout(top)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        self.title = QLineEdit()
        self.title.textChanged.connect(self._changed)
        self.motion = QComboBox()
        for m in MOTIONS:
            self.motion.addItem(MOTION_INFO[m][0], m)
        self.motion.currentIndexChanged.connect(self._motion_changed)
        self.overlay = QComboBox()
        for o in OVERLAYS:
            self.overlay.addItem("No extra effect" if o == "none" else o.title(), o)
        self.overlay.currentIndexChanged.connect(self._changed)
        self.direction = QComboBox()
        for d, t in zip(DIRECTIONS, ("Clockwise", "Counter-clockwise", "Both sides (mirror)")):
            self.direction.addItem(t, d)
        self.direction.currentIndexChanged.connect(self._changed)
        form.addWidget(label("Name"), 0, 0)
        form.addWidget(self.title, 0, 1)
        form.addWidget(label("Effect"), 0, 2)
        form.addWidget(self.motion, 0, 3)
        form.addWidget(label("Extra effect"), 1, 0)
        form.addWidget(self.overlay, 1, 1)
        form.addWidget(label("Direction"), 1, 2)
        form.addWidget(self.direction, 1, 3)
        v.addLayout(form)
        self.desc = label("", "muted", wrap=True)
        v.addWidget(self.desc)

        v.addWidget(label("Colours", "h2"))
        prow = QHBoxLayout()
        self.pal_box = QHBoxLayout()
        prow.addLayout(self.pal_box)
        add = QPushButton("+")
        add.setFixedSize(34, 34)
        add.clicked.connect(self._add_color)
        prow.addWidget(add)
        prow.addSpacing(24)
        prow.addWidget(label("Accent / sparkle"))
        self.accent = Swatch("#ffffff", lambda s, h: self._set_accent(h))
        prow.addWidget(self.accent)
        prow.addStretch(1)
        v.addLayout(prow)

        self.paint_box = QFrame()
        self.paint_box.setObjectName("card")
        pb = QHBoxLayout(self.paint_box)
        pb.addWidget(label("Brush"))
        self.brush_sw = Swatch(self.brush, lambda s, h: setattr(self, "brush", h))
        pb.addWidget(self.brush_sw)
        for t, fn in (("Fill all", lambda: self._fill(None)), ("Left", lambda: self._fill("left")),
                      ("Top", lambda: self._fill("top")), ("Right", lambda: self._fill("right")),
                      ("Bottom", lambda: self._fill("bottom")), ("From colours", self._from_palette),
                      ("Clear", lambda: self._fill(None, "#000000"))):
            b = QPushButton(t)
            b.clicked.connect(fn)
            pb.addWidget(b)
        pb.addStretch(1)
        v.addWidget(self.paint_box)

        v.addWidget(label("Feel", "h2"))
        self.sliders = {
            "speed": Slider("Speed", 0, 1, 0.4, lambda x: self._set("speed", x), pct),
            "intensity": Slider("Intensity", 0, 1, 0.5, lambda x: self._set("intensity", x), pct),
            "brightness": Slider("Scene brightness", 0.05, 1, 0.8, lambda x: self._set("brightness", x), pct),
            "background": Slider("Other LEDs (0 = off)", 0, 1, 0, lambda x: self._set("background", x), pct),
            "tail": Slider("Tail / width", 0, 1, 0.3, lambda x: self._set("tail", x), pct),
            "rotate": Slider("Spin painted LEDs", -1, 1, 0, lambda x: self._set("rotate", x), lambda x: f"{x:+.2f}"),
        }
        for s in self.sliders.values():
            v.addWidget(s)
        crow = QHBoxLayout()
        crow.addWidget(label("Moving lights / bands"))
        self.count = QSpinBox()
        self.count.setRange(1, 8)
        self.count.valueChanged.connect(lambda x: self._set("count", int(x)))
        crow.addWidget(self.count)
        crow.addStretch(1)
        v.addLayout(crow)

        brow = QHBoxLayout()
        self.saved = label("", "muted")
        brow.addWidget(self.saved, 1)
        new = QPushButton("New")
        new.clicked.connect(lambda: self.load(None, None))
        brow.addWidget(new)
        save_new = QPushButton("Save as new")
        save_new.clicked.connect(lambda: self.save(as_new=True))
        brow.addWidget(save_new)
        save = QPushButton("Save to Custom")
        save.setObjectName("primary")
        save.clicked.connect(lambda: self.save())
        brow.addWidget(save)
        v.addLayout(brow)
        v.addStretch(1)
        self.load(None, None, push=False)

    # ---- state <-> widgets
    def load(self, sc, key, push=True):
        self._loading = True
        if sc is None:
            sd = dict(self.NEW)
        else:
            sd = dict(sc)
            if not (key and key.startswith("custom:")):
                sd["title"] = sd.get("title", "scene") + " (mine)"
                key = None
        self.sd = normalize_scene(sd)
        self.key = key
        self.heading.setText("Edit" if key else "Create")
        self.title.setText(self.sd["title"])
        self.motion.setCurrentIndex(MOTIONS.index(self.sd["motion"]))
        self.overlay.setCurrentIndex(OVERLAYS.index(self.sd["overlay"]))
        self.direction.setCurrentIndex(DIRECTIONS.index(self.sd["direction"]))
        for k, s in self.sliders.items():
            s.set(self.sd[k])
        self.count.setValue(self.sd["count"])
        self.accent.set_hex(self.sd["accent"])
        self._rebuild_palette()
        self._loading = False
        self._motion_changed(push=push)
        self.saved.setText(f"Editing “{self.sd['title']}”" if key else "Not saved yet")

    def _rebuild_palette(self):
        while self.pal_box.count():
            w = self.pal_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, h in enumerate(self.sd["palette"]):
            self.pal_box.addWidget(Swatch(h, self._pal_pick, self._pal_remove))

    def _pal_pick(self, sw, h):
        idx = [self.pal_box.itemAt(i).widget() for i in range(self.pal_box.count())].index(sw)
        self.sd["palette"][idx] = h
        self._changed()

    def _pal_remove(self, sw):
        if len(self.sd["palette"]) <= 1:
            return
        idx = [self.pal_box.itemAt(i).widget() for i in range(self.pal_box.count())].index(sw)
        self.sd["palette"].pop(idx)
        self._rebuild_palette()
        self._changed()

    def _add_color(self):
        if len(self.sd["palette"]) >= 8:
            return
        c = QColorDialog.getColor(QColor(self.sd["palette"][-1]), self, "Add a colour")
        if c.isValid():
            self.sd["palette"].append(c.name())
            self._rebuild_palette()
            self._changed()

    def _set_accent(self, h):
        self.sd["accent"] = h
        self._changed()

    def _set(self, k, v):
        self.sd[k] = v
        self._changed()

    def _motion_changed(self, *_, push=True):
        m = self.motion.currentData()
        self.desc.setText(MOTION_INFO[m][1])
        paint = m == "paint"
        self.paint_box.setVisible(paint)
        self.sliders["rotate"].setVisible(paint)
        self.st.preview.paint_mode = paint and self.st.side.currentRow() == Studio.PAGES.index("Create")
        if paint and not self.sd.get("leds"):
            self._from_palette(push=False)
        if push:
            self._changed()

    def _changed(self, *_):
        if self._loading:
            return
        self.sd["title"] = self.title.text().strip() or "My scene"
        self.sd["motion"] = self.motion.currentData()
        self.sd["overlay"] = self.overlay.currentData()
        self.sd["direction"] = self.direction.currentData()
        self.sd = normalize_scene(self.sd)
        self.local = SceneMode(self.sd, self.st.engine.layout)
        self._push_timer.start(45)

    def _push(self):
        if self.live.isChecked():
            self.st.ctrl.apply([{"scene_def": dict(self.sd), "preview": True}])

    # ---- paint tools
    def _leds(self):
        n = self.st.engine.layout.n
        leds = list(self.sd.get("leds") or ["#000000"] * n)
        return (leds + ["#000000"] * n)[:n]

    def paint_led(self, i):
        if self.sd["motion"] != "paint":
            return
        leds = self._leds()
        leds[i] = self.brush
        self.sd["leds"] = leds
        self._changed()

    def _fill(self, side, color=None):
        L = self.st.engine.layout
        leds = self._leds()
        for i in range(L.n):
            if side is None or L.side[i] == side:
                leds[i] = color or self.brush
        self.sd["leds"] = leds
        self._changed()

    def _from_palette(self, push=True):
        L = self.st.engine.layout
        cols = Palette(self.sd["palette"])(L.u, cyclic=True)
        from .colorutil import linear_to_srgb
        self.sd["leds"] = [rgb_to_hex(c) for c in linear_to_srgb(cols)]
        if push:
            self._changed()

    # ---- preview + save
    def local_frame(self):
        now = time.perf_counter()
        dt, self._t_last = min(0.1, now - self._t_last), now
        col = self.local.render(now, dt) * float(self.st.engine.look["brightness"])
        return (np.clip(col, 0, 1) ** (1 / 2.2) * 255 + 0.5).astype(np.uint8)

    def save(self, as_new=False):
        key = scenelib.save_custom(self.sd, key=None if as_new else self.key)
        self.st.engine.reload_scenes()
        self.key = key
        self.heading.setText("Edit")
        self.st.ctrl.apply([{"scene": key}])
        self.saved.setText(f"✓ Saved “{self.sd['title']}” to Custom")
        if "Custom" in self.st.pages:
            self.st.pages["Custom"].refresh()


class ScreenPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        eng, ap = st.engine, st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.addWidget(label("Screen sync", "h1"))
        row = QHBoxLayout()
        for t, k in (("Screen sync", "screen"), ("Movie", "movie"), ("Gaming", "gaming")):
            b = QPushButton(t)
            b.clicked.connect(lambda *_, k=k: ap([{"scene": k}]))
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(label("Response", "h2"))
        rrow = QHBoxLayout()
        self.resp = {}
        for k, t in (("soft", "Soft (cinematic)"), ("normal", "Normal"), ("instant", "Instant (gaming)")):
            b = QPushButton(t)
            b.setCheckable(True)
            b.clicked.connect(lambda *_, k=k: ap([{"smoothing": k}]))
            rrow.addWidget(b)
            self.resp[k] = b
        rrow.addStretch(1)
        v.addLayout(rrow)
        v.addWidget(Slider("Colour saturation", 0.5, 2.0, eng.look["saturation"],
                           lambda x: ap([{"saturation": x, "preview": True}]), lambda x: f"{x:.2f}x"))
        v.addWidget(Slider("Edge depth", 0.05, 0.30, eng.cfg["capture"]["depth"], self._depth,
                           lambda x: f"{round(x * 100)}%"))
        arow = QHBoxLayout()
        arow.addWidget(label("Movie black bars"))
        self.aspect = QComboBox()
        for t, k in (("Detect automatically", "auto"), ("21:9 movie (bars top & bottom)", "21:9"),
                     ("4:3 (bars left & right)", "4:3"), ("16:9 (no crop)", "16:9"), ("Off - use the whole screen", "off")):
            self.aspect.addItem(t, k)
        c = eng.cfg["capture"]
        cur = c.get("aspect", "auto") if c.get("letterbox", True) else "off"
        self.aspect.setCurrentIndex(max(0, self.aspect.findData(cur)))
        self.aspect.currentIndexChanged.connect(self._aspect)
        arow.addWidget(self.aspect, 1)
        v.addLayout(arow)
        mrow = QHBoxLayout()
        mrow.addWidget(label("Monitor"))
        self.monitor = QComboBox()
        self.monitor.addItem("Primary monitor (automatic)", ("primary", None))
        try:
            from .capture import list_monitors
            for m in list_monitors():
                self.monitor.addItem(f"{m['name']}  ·  {m['width']}x{m['height']}{'  ·  primary' if m['primary'] else ''}"
                                     f"  ·  {m['device']}", (m["device"], m["name"]))
        except Exception:
            pass
        want = c.get("monitor", "primary")
        for i in range(self.monitor.count()):
            dev, name = self.monitor.itemData(i)
            if dev == want or (c.get("monitor_name") and name == c.get("monitor_name")):
                self.monitor.setCurrentIndex(i)
                break
        self.monitor.currentIndexChanged.connect(
            lambda *_: eng.set_capture_monitor(*self.monitor.currentData()))
        mrow.addWidget(self.monitor, 1)
        v.addLayout(mrow)
        self.info = label("", "muted", wrap=True)
        v.addWidget(self.info)
        v.addStretch(1)

    def _depth(self, x):
        self.st.engine.cfg["capture"]["depth"] = round(x, 3)
        self.st.engine.cfg.save_soon()

    def _aspect(self, *_):
        k = self.aspect.currentData()
        c = self.st.engine.cfg["capture"]
        c["letterbox"] = k != "off"
        c["aspect"] = k if k != "off" else c.get("aspect", "auto")
        self.st.engine.cfg.save_soon()

    def tick(self, s):
        for k, b in self.resp.items():
            b.setChecked(s["smoothing"] == k)
        cap = s.get("capture") or {}
        self.info.setText(f"Capture: {cap.get('output') or '-'} on {cap.get('adapter') or '-'}"
                          f"{' · running' if cap.get('running') else ' · idle'}"
                          + (f" · {cap.get('note')}" if cap.get("note") else "")
                          + (f" · {cap.get('error')}" if cap.get("error") else "")
                          + "\nLED layout: " + ", ".join(f"{side} {n}" for side, n in s.get("layout", [])))


class MusicPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.addWidget(label("Music sync", "h1"))
        v.addWidget(label("Reacts to whatever your speakers/headphones play. Presets include Ambit's Pop, Rock, Folk, "
                          "Electronic, Jazz and Absolute Music.", "muted", wrap=True))
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: st.ctrl.apply([{"scene": k}]))
        items = [(k, sc) for k, sc in st.engine.scenes.items() if sc.get("type") == "music"]
        items.sort(key=lambda kv: (kv[1].get("source") != "halo", kv[1].get("title")))
        self.grid.set_scenes(items)
        self.grid.setFixedHeight(250)
        v.addWidget(self.grid)
        srow = QHBoxLayout()
        srow.addWidget(label("Style"))
        self.style = QComboBox()
        for k, d in MUSIC_STYLES.items():
            self.style.addItem(d, k)
        self.style.currentIndexChanged.connect(lambda *_: st.ctrl.apply([{"mode": "music", "style": self.style.currentData()}]))
        srow.addWidget(self.style, 1)
        v.addLayout(srow)
        v.addWidget(Slider("Sensitivity", 0, 1, st.engine.cfg["music"]["sensitivity"],
                           lambda x: st.ctrl.apply([{"music_sensitivity": x, "preview": True}]), pct))
        self.info = label("", "muted")
        v.addWidget(self.info)
        v.addStretch(1)

    def tick(self, s):
        self.info.setText("Listening to your speakers" if s["music_alive"] else "Not listening (start a music scene)")


class SettingsPage(QWidget):
    def __init__(self, st, autostart_get, autostart_set):
        super().__init__()
        self.st = st
        cfg, eng, ap = st.engine.cfg, st.engine, st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.addWidget(label("Settings", "h1"))

        v.addWidget(label("Colour", "h2"))
        v.addWidget(Slider("Warmth", -1, 1, eng.look["warmth"], lambda x: ap([{"warmth": x, "preview": True}]),
                           lambda x: f"{x:+.2f}"))
        v.addWidget(Slider("LED gamma", 1.0, 3.0, eng.look["gamma"], self._gamma, lambda x: f"{x:.2f}"))
        for i, ch in enumerate("RGB"):
            v.addWidget(Slider(f"White balance {ch}", 0.5, 1.0, eng.look["white_balance"][i],
                               lambda x, i=i: self._wb(i, x), pct))

        v.addWidget(label("AI", "h2"))
        a = cfg["ai"]
        g = QGridLayout()
        self.provider = QComboBox()
        for t, k in (("Claude Code (your Claude Pro)", "claude_code"), ("OpenAI / ChatGPT API key", "openai"),
                     ("Ollama (offline, free)", "ollama"), ("Off", "none")):
            self.provider.addItem(t, k)
        self.provider.setCurrentIndex(max(0, self.provider.findData(a["provider"])))
        self.provider.currentIndexChanged.connect(lambda *_: self._ai("provider", self.provider.currentData()))
        g.addWidget(label("Provider"), 0, 0)
        g.addWidget(self.provider, 0, 1)
        self.key = QLineEdit(a.get("openai_api_key", ""))
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-...")
        self.key.editingFinished.connect(lambda: self._ai("openai_api_key", self.key.text().strip()))
        g.addWidget(label("OpenAI API key"), 1, 0)
        g.addWidget(self.key, 1, 1)
        for row, (t, k) in enumerate((("OpenAI model", "openai_model"), ("Claude model", "claude_model"),
                                      ("Ollama model", "ollama_model")), start=2):
            e = QLineEdit(str(a.get(k, "")))
            e.editingFinished.connect(lambda e=e, k=k: self._ai(k, e.text().strip()))
            g.addWidget(label(t), row, 0)
            g.addWidget(e, row, 1)
        v.addLayout(g)

        v.addWidget(label("General", "h2"))
        auto = QCheckBox("Start Halo with Windows (in the tray)")
        auto.setChecked(autostart_get())
        auto.toggled.connect(autostart_set)
        v.addWidget(auto)
        amb = QCheckBox("Close Ambit automatically when Halo starts")
        amb.setChecked(bool(cfg["close_ambit"]))
        amb.toggled.connect(lambda on: (cfg.data.__setitem__("close_ambit", bool(on)), cfg.save_soon()))
        v.addWidget(amb)
        hrow = QHBoxLayout()
        hrow.addWidget(label("Search hotkey (restart Halo to apply)"))
        hk = QLineEdit(cfg["hotkey"])
        hk.editingFinished.connect(lambda: (cfg.data.__setitem__("hotkey", hk.text().strip().lower()), cfg.save_soon()))
        hrow.addWidget(hk, 1)
        v.addLayout(hrow)
        self.dev = label("", "muted", wrap=True)
        v.addWidget(self.dev)
        crow = QHBoxLayout()
        corner = QPushButton("Check LED corners (20 s)")
        corner.clicked.connect(lambda: eng.corner_test(20))
        crow.addWidget(corner)
        crow.addWidget(label("At every corner you should see one red and one green LED, one on each side of the corner.",
                             "muted", wrap=True), 1)
        v.addLayout(crow)
        brow = QHBoxLayout()
        b1 = QPushButton("Open settings folder")
        b1.clicked.connect(lambda: os.startfile(str(APP_DIR)))
        brow.addWidget(b1)
        b2 = QPushButton("Open custom scenes folder")
        b2.clicked.connect(lambda: os.startfile(str(scenelib.CUSTOM_DIR)))
        brow.addWidget(b2)
        brow.addStretch(1)
        v.addLayout(brow)
        v.addStretch(1)

    def _gamma(self, x):
        self.st.engine.look["gamma"] = round(x, 2)
        self.st.engine.cfg.save_soon()

    def _wb(self, i, x):
        wb = list(self.st.engine.look["white_balance"])
        wb[i] = round(x, 3)
        self.st.engine.look["white_balance"] = wb
        self.st.engine.cfg.save_soon()

    def _ai(self, k, val):
        self.st.engine.cfg["ai"][k] = val
        self.st.engine.cfg.save_soon()

    def tick(self, s):
        info = self.st.engine.device.info or {}
        self.dev.setText(f"Strip: {s['device']} on {s['port'] or '-'} · {info.get('led_count', '?')} LEDs reported "
                         f"({info.get('segments', '')}) · {s['fps']:.0f} updates/s")


# ---------------------------------------------------------------- main window
class Studio(QMainWindow):
    PAGES = ("Home", "Scenes", "Custom", "Create", "Screen", "Music", "Settings")
    ICONS = ("⌂", "▦", "★", "✎", "▭", "♪", "⚙")

    def __init__(self, engine, ctrl, icon, autostart_get, autostart_set):
        super().__init__()
        self.engine, self.ctrl = engine, ctrl
        self.setWindowTitle("Halo")
        self.setWindowIcon(icon)
        self.resize(1200, 860)
        self.setStyleSheet(STYLE)
        root = QWidget()
        root.setObjectName("root")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.side = QListWidget()
        self.side.setObjectName("side")
        self.side.setFixedWidth(176)
        self.side.setFocusPolicy(Qt.NoFocus)
        for ic, p in zip(self.ICONS, self.PAGES):
            self.side.addItem(QListWidgetItem(f"{ic}   {p}"))
        h.addWidget(self.side)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.preview = LedPreview(engine.layout, self._preview_source)
        right.addWidget(self.preview)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        self.setCentralWidget(root)

        self.pages = {}
        self.pages["Home"] = HomePage(self)
        self.pages["Scenes"] = ScenesPage(self)
        self.pages["Custom"] = CustomPage(self)
        self.pages["Create"] = EditorPage(self)
        self.pages["Screen"] = ScreenPage(self)
        self.pages["Music"] = MusicPage(self)
        self.pages["Settings"] = SettingsPage(self, autostart_get, autostart_set)
        for p in self.PAGES:
            w = self.pages[p]
            self.stack.addWidget(page_scroll(w) if p in ("Create", "Settings", "Home") else w)
        self.side.currentRowChanged.connect(self._page)
        self.side.setCurrentRow(0)
        self.preview.led_pressed.connect(self.pages["Create"].paint_led)

        self._custom_sig = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(700)
        self._tick()

    def _page(self, i):
        self.stack.setCurrentIndex(i)
        ed = self.pages["Create"]
        self.preview.paint_mode = self.PAGES[i] == "Create" and ed.sd["motion"] == "paint"

    def _preview_source(self):
        ed = self.pages.get("Create") if hasattr(self, "pages") else None
        if ed is not None and self.PAGES[self.side.currentRow()] == "Create" and not ed.live.isChecked():
            return ed.local_frame()
        return self.engine.out

    def edit(self, sc, key):
        self.pages["Create"].load(sc, key)
        self.side.setCurrentRow(self.PAGES.index("Create"))

    def _tick(self):
        s = self.engine.snapshot()
        for name in ("Home", "Screen", "Music", "Settings"):
            self.pages[name].tick(s)
        sig = tuple(sorted(k for k in self.engine.scenes if k.startswith("custom:")))
        if sig != self._custom_sig:
            self._custom_sig = sig
            self.pages["Custom"].refresh()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def snapshot(self, page, path):
        """Render this window (not the screen) to a PNG - used for testing the UI."""
        if page in self.PAGES:
            self.side.setCurrentRow(self.PAGES.index(page))
        QTimer.singleShot(300, lambda: self.grab().save(path))

    def closeEvent(self, e):           # keep running in the tray
        e.ignore()
        self.hide()
