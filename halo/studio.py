"""MITSUKO Halo Studio - the main window."""
import os
import pathlib
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QCheckBox, QScrollArea, QComboBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from . import scenes as scenelib
from . import theme as themes
from .ai import enabled as ai_enabled
from .ai import generate_scene
from .colorutil import linear_to_srgb, rgb_to_hex
from .config import APP_DIR
from .effects import DIRECTIONS, MOTION_INFO, MOTIONS, OVERLAYS, Palette, SceneMode, normalize_scene
from .icons import icon, pixmap
from .music import MUSIC_STYLES
from .widgets import (CURRENT, Card, FlowLayout, FxButton, Group, RootBackground, Slider, Stepper, Swatch,
                      ThemeCard, icon_color, label, page_scroll, pct, tok)

ASSETS = pathlib.Path(__file__).with_name("assets")
NAV = [("Home", "house", "#60a5fa"), ("Scenes", "layout-grid", "#a78bfa"), ("Custom", "star", "#fbbf24"),
       ("Create", "wand-sparkles", "#f472b6"), ("Screen", "monitor", "#22d3ee"), ("Music", "music", "#34d399"),
       ("Settings", "settings", "#94a3b8")]
QUICK = [("Screen sync", "screen", "monitor", "#22d3ee"), ("Movie", "movie", "clapperboard", "#fbbf24"),
         ("Action movie", "action movie", "zap", "#fb923c"), ("Gaming", "gaming", "gamepad-2", "#f87171"),
         ("Music", "music", "music", "#34d399"), ("Music video", "music video", "monitor-play", "#f472b6"),
         ("Warm", "warm", "sun", "#fbbf24"), ("Study", "study", "lightbulb", "#facc15"),
         ("Coding", "coding", "cpu", "#60a5fa"), ("Chase", "chase", "rocket", "#22d3ee"),
         ("Fairy lights", "fairy lights", "sparkles", "#f9a8d4"), ("Surprise me", None, "wand-sparkles", "#a78bfa")]
PERF = [("Warm", "warm"), ("Natural", "natural white"), ("Cool white", "cool white"), ("Study", "study"),
        ("Work", "work"), ("Coding", "coding"), ("Relax", "relax"), ("Night", "night")]


class _Sig(QObject):
    text = Signal(str)
    scene = Signal(object)
    err = Signal(str)


def current_key(s):
    """The key a mode/scene button should show as active."""
    if s["scene"]:
        return s["scene"]
    return {"screen": "screen", "music": "music"}.get(s["mode"])


def scene_pixmap(sc, fav=False, w=136, h=76):
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), 11, 11)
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
    shade.setColorAt(1, QColor(0, 0, 0, 160))
    p.fillRect(0, 0, w, h, shade)
    p.setPen(QColor(255, 255, 255, 225))
    f = p.font()
    f.setPointSize(8)
    p.setFont(f)
    cap = {"screen": "screen sync", "music": "music · " + str(sc.get("style", ""))}.get(kind, sc.get("motion", ""))
    if sc.get("overlay", "none") not in ("none", None) and kind == "dynamic":
        cap += " + " + sc["overlay"]
    p.drawText(QRectF(8, h - 20, w - 12, 16), Qt.AlignLeft | Qt.AlignVCenter, cap)
    p.setClipping(False)
    if fav:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawEllipse(QPointF(w - 15, 15), 11, 11)
        p.drawPixmap(w - 23, 7, pixmap("star", "#fbbf24", 16, 1.0, 2.6))
    p.setPen(QPen(QColor(255, 255, 255, 35), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 11, 11)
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
        self.setFixedHeight(280)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.interval = 33

    def set_interval(self, ms):
        if ms != self.interval:
            self.interval = ms
            if self.timer.isActive():
                self.timer.start(ms)

    def showEvent(self, e):
        self.timer.start(self.interval)
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()                      # no work while the window is hidden
        super().hideEvent(e)

    def _geom(self):
        w, h, m = self.width(), self.height(), 36
        mw = min(w - 2 * m, (h - 2 * m) * 16 / 9)
        mh = mw * 9 / 16
        return (w - mw) / 2, (h - mh) / 2 - 4, mw, mh

    def _points(self):
        x0, y0, mw, mh = self._geom()
        L, off = self.L, 14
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
        for i in range(self.L.n):
            r, g, b = (int(v) for v in cols[i])
            if max(r, g, b) > 4:
                gr = QRadialGradient(QPointF(px[i], py[i]), 26)
                gr.setColorAt(0, QColor(r, g, b, 150))
                gr.setColorAt(1, QColor(r, g, b, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(gr)
                p.drawEllipse(QPointF(px[i], py[i]), 26, 26)
        p.setPen(QPen(QColor(90, 90, 110, 160), 2))
        p.setBrush(QColor(6, 6, 10, 235))
        p.drawRoundedRect(QRectF(x0, y0, mw, mh), 9, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(50, 50, 64, 200))
        p.drawRoundedRect(QRectF(x0 + mw / 2 - 28, y0 + mh + 3, 56, 9), 3, 3)
        for i in range(self.L.n):
            r, g, b = (int(v) for v in cols[i])
            on = max(r, g, b) > 4
            p.setBrush(QColor(r, g, b) if on else QColor(40, 40, 52))
            p.setPen(QPen(QColor(255, 255, 255, 70 if on else 25), 1))
            p.drawEllipse(QPointF(px[i], py[i]), 4.8, 4.8)
        p.setPen(QColor(150, 150, 170))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        p.drawText(QPointF(px[0] - 36, py[0] + 4), "LED 1")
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
        self.setGridSize(QSize(154, 114))
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setSpacing(4)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.itemClicked.connect(lambda it: self.picked.emit(it.data(Qt.UserRole)))
        self.customContextMenuRequested.connect(self._menu)
        self._icons = {}

    def set_scenes(self, items, favs=()):
        self.clear()
        for key, sc in items:
            fav = key in favs
            sig = (key, str(sc.get("palette")), sc.get("motion"), str(sc.get("leds"))[:60], fav)
            pm = self._icons.get(sig)
            if pm is None:
                pm = self._icons[sig] = scene_pixmap(sc, fav)
            it = QListWidgetItem(pm, sc.get("title", key))
            it.setData(Qt.UserRole, key)
            it.setToolTip(f"{sc.get('title', key)} · {sc.get('category', '')}" + ("  ★" if fav else ""))
            self.addItem(it)

    def _menu(self, pos):
        it = self.itemAt(pos)
        if it:
            self.menu_requested.emit(it.data(Qt.UserRole), self.mapToGlobal(pos))


def scene_menu(st, key, parent, extra=None):
    sc = st.engine.scenes.get(key, {})
    m = QMenu(parent)
    m.addAction(icon("play", tok("text")), "Play").triggered.connect(lambda: st.ctrl.apply([{"scene": key}]))
    fav = key in st.favs
    m.addAction(icon("star", "#fbbf24"), "Remove from favourites" if fav else "Add to favourites").triggered.connect(
        lambda: st.toggle_fav(key))
    for item in extra or []:
        if item is None:
            m.addSeparator()
        else:
            ic, text, fn = item
            m.addAction(icon(ic, tok("text")), text).triggered.connect(fn)
    if sc.get("type", "dynamic") == "dynamic" and not extra:
        m.addAction(icon("pencil", tok("text")), "Edit a copy in Create").triggered.connect(lambda: st.edit(sc, None))
    return m


def _page(margins=(26, 20, 26, 20)):
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(*margins)
    v.setSpacing(14)
    return w, v


# ---------------------------------------------------------------- Home
class HomePage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        ap = st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 20)
        v.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("Home", "h1"))
        top.addStretch(1)
        self.status = label("", "muted")
        top.addWidget(self.status)
        v.addLayout(top)

        hero = Card()
        row = QHBoxLayout()
        self.power = FxButton("Lights on", "power", "#34d399", kind="power", checkable=True)
        self.power.clicked.connect(lambda on: ap([{"power": on}]))
        row.addWidget(self.power)
        col = QVBoxLayout()
        self.now = label("", "h2")
        self.sub = label("", "muted")
        col.addWidget(self.now)
        col.addWidget(self.sub)
        row.addLayout(col, 1)
        hero.body.addLayout(row)
        self.bright = Slider("Brightness", 0.02, 1.0, st.engine.look["brightness"],
                             lambda x: ap([{"brightness": x, "preview": True}]), pct, name_w=110)
        hero.body.addWidget(self.bright)
        v.addWidget(hero)

        perf = Card("Performance mode", "leaf", "#34d399",
                    "A still light at full brightness. Screen capture, audio and animations stop, so CPU, GPU "
                    "and RAM stay free for focused work.")
        prow = QHBoxLayout()
        self.perf_btn = FxButton("Turn on", "power", "#34d399", checkable=True)
        self.perf_btn.clicked.connect(lambda on: ap([{"performance": on}]))
        prow.addWidget(self.perf_btn)
        prow.addSpacing(10)
        self.perf_group = Group(lambda k: ap([{"performance": True, "performance_scene": k}]))
        for t, k in PERF:
            prow.addWidget(self.perf_group.add(k, FxButton(t, kind="chip")))
        prow.addStretch(1)
        perf.body.addLayout(prow)
        v.addWidget(perf)

        self.fav_card = Card("Favourites", "star", "#fbbf24")
        fav_w = QWidget()
        self.fav_flow = FlowLayout(fav_w, 8)
        self.fav_card.body.addWidget(fav_w)
        self._fav_sig = None
        v.addWidget(self.fav_card)

        quick = Card("Quick", "zap", "#a78bfa")
        grid = QGridLayout()
        grid.setSpacing(8)
        self.quick = Group(self._quick)
        for i, (t, key, ic, c) in enumerate(QUICK):
            b = FxButton(t, ic, c, kind="tile", checkable=key is not None)
            b.setMinimumHeight(46)
            if key:
                self.quick.add(key, b)
            else:
                b.clicked.connect(lambda *_: ap([{"random": True}]))
            grid.addWidget(b, i // 4, i % 4)
        quick.body.addLayout(grid)
        v.addWidget(quick)

        cmd = Card("Command", "search", "#60a5fa",
                   "Same as Ctrl+Alt+L. Try: warm 40% · red chase · others off · performance mode · "
                   "rainy night in tokyo (AI)")
        self.cmd = QLineEdit()
        self.cmd.setPlaceholderText("Type anything and press Enter…")
        self.cmd.returnPressed.connect(self._run)
        cmd.body.addWidget(self.cmd)
        self.result = label("", "muted")
        cmd.body.addWidget(self.result)
        self._sig = _Sig()
        self._sig.text.connect(self.result.setText)
        v.addWidget(cmd)
        v.addStretch(1)

    def _quick(self, key):
        self.quick.set_active(key)                       # instant feedback
        self.st.ctrl.apply([{"scene": key}])

    def _run(self):
        text = self.cmd.text().strip()
        if not text:
            return
        self.result.setText("Working…")

        def work():
            ok, lab = self.st.ctrl.run_text(text)
            self._sig.text.emit(("✓ " if ok else "⚠ ") + lab)

        threading.Thread(target=work, daemon=True).start()

    def refresh_favs(self):
        favs = [k for k in self.st.favs if k in self.st.engine.scenes]
        sig = tuple(favs)
        if sig == self._fav_sig:
            return
        self._fav_sig = sig
        self.fav_flow.clear()
        for k in favs:
            b = FxButton(self.st.engine.scenes[k].get("title", k), "star", "#fbbf24", kind="chip")
            b.clicked.connect(lambda *_, k=k: self.st.ctrl.apply([{"scene": k}]))
            self.fav_flow.addWidget(b)
        self.fav_card.setVisible(bool(favs))

    def tick(self, s):
        self.power.setChecked(s["power"])
        self.power.setText("Lights on" if s["power"] else "Lights off")
        self.now.setText(f"Now: {s['scene_title'] or '-'}" + ("   (auto)" if s.get("auto") else ""))
        bits = []
        if s["mode"] == "screen":
            bits.append(f"screen sync · {s['screen_style']} feel · {s['smoothing']} response")
            if s["music_react"]:
                bits.append("beat reactive")
        if s["performance"]:
            bits = ["performance mode · capture and audio stopped"]
        self.sub.setText(" · ".join(bits))
        if not self.bright.s.isSliderDown():
            self.bright.set(s["brightness"])
        self.perf_btn.setChecked(s["performance"])
        self.perf_btn.setText("On" if s["performance"] else "Turn on")
        self.perf_group.set_active(s["performance_scene"])
        self.quick.set_active(None if s["performance"] else current_key(s))
        cap = s.get("capture") or {}
        dev = {"connected": f"strip on {s['port']}", "busy": "strip busy (Ambit open?)"}.get(s["device"], "strip not found")
        self.status.setText(f"{dev} · {s['fps']:.0f} updates/s" + (f" · capture on {cap.get('adapter')}" if cap.get("running") else ""))
        self.refresh_favs()


# ---------------------------------------------------------------- Scenes
class ScenesPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        self.cat = "All"
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 12)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Scenes", "h1"))
        top.addStretch(1)
        self.count = label("", "muted")
        top.addWidget(self.count)
        v.addLayout(top)
        v.addWidget(label("Halo's scenes plus everything Ambit had (98 scenes, 42 colour cards, 6 music presets). "
                          "Click to play · right-click to favourite or edit a copy.", "muted", wrap=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter scenes…")
        self.search.textChanged.connect(self.refresh)
        v.addWidget(self.search)
        chips = QWidget()
        flow = FlowLayout(chips, 6)
        v.addWidget(chips)
        self.chips = Group(self._set_cat)
        for c in ["All", "★ Favourites"] + scenelib.categories(st.engine.scenes):
            flow.addWidget(self.chips.add(c, FxButton(c, kind="chip")))
        self.chips.set_active("All")
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: st.ctrl.apply([{"scene": k}]))
        self.grid.menu_requested.connect(lambda k, pos: scene_menu(st, k, self).exec(pos))
        v.addWidget(self.grid, 1)
        self.refresh()

    def _set_cat(self, c):
        self.cat = c
        self.refresh()

    def refresh(self):
        q = self.search.text().strip().lower()
        favs = set(self.st.favs)
        items = []
        for key, sc in self.st.engine.scenes.items():
            if sc.get("source") == "custom" and self.cat != "★ Favourites":
                continue
            if self.cat == "★ Favourites" and key not in favs:
                continue
            if self.cat not in ("All", "★ Favourites") and sc.get("category") != self.cat:
                continue
            if q and q not in sc.get("title", "").lower() and not any(q in t for t in sc.get("tags", [])):
                continue
            items.append((key, sc))
        order = {c: i for i, c in enumerate(scenelib.CATEGORY_ORDER)}
        items.sort(key=lambda kv: (kv[0] not in favs, order.get(kv[1].get("category"), 99),
                                   kv[1].get("source") != "halo", kv[1].get("title", "")))
        self.grid.set_scenes(items, favs)
        self.count.setText(f"{len(items)} scenes")


# ---------------------------------------------------------------- Custom
class CustomPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 12)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Custom", "h1"))
        top.addStretch(1)
        new = FxButton("New scene", "plus", kind="primary")
        new.clicked.connect(lambda: st.edit(None, None))
        top.addWidget(new)
        self.ai_new = FxButton("New with AI", "wand-sparkles", "#f472b6")
        self.ai_new.clicked.connect(self._new_ai)
        top.addWidget(self.ai_new)
        folder = FxButton("Open folder", "folder-open", "#fbbf24")
        folder.clicked.connect(lambda: os.startfile(str(scenelib.CUSTOM_DIR)))
        top.addWidget(folder)
        v.addLayout(top)
        v.addWidget(label(f"Your scenes and the ones the AI made, saved as files in {scenelib.CUSTOM_DIR}. "
                          "Click to play · right-click to favourite, edit, duplicate or delete.", "muted", wrap=True))
        self.empty = label("No custom scenes yet. Make one with New scene or New with AI.", "muted")
        v.addWidget(self.empty)
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: st.ctrl.apply([{"scene": k}]))
        self.grid.itemDoubleClicked.connect(lambda it: self._edit(it.data(Qt.UserRole)))
        self.grid.menu_requested.connect(self._menu)
        v.addWidget(self.grid, 1)
        self.refresh()

    def refresh(self):
        items = [(k, sc) for k, sc in self.st.engine.scenes.items() if sc.get("source") == "custom"]
        items.sort(key=lambda kv: (kv[0] not in self.st.favs, kv[1].get("title", "").lower()))
        self.grid.set_scenes(items, set(self.st.favs))
        self.empty.setVisible(not items)

    def tick(self, s):
        on = ai_enabled(self.st.engine.cfg["ai"])
        self.ai_new.setEnabled(on)
        self.ai_new.setToolTip("" if on else "AI is off - pick a provider in Settings")

    def _new_ai(self):
        text, ok = QInputDialog.getText(self, "New scene with AI", "Describe the scene (e.g. slow ocean waves, teal and deep blue):")
        if ok and text.strip():
            self.st.edit(None, None)
            ed = self.st.pages["Create"]
            ed.ai_text.setText(text.strip())
            ed.generate()

    def _edit(self, key):
        sc = self.st.engine.scenes.get(key)
        if sc and sc.get("type", "dynamic") == "dynamic":
            self.st.edit(sc, key)

    def _menu(self, key, pos):
        sc = self.st.engine.scenes.get(key, {})
        extra = [("pencil", "Edit", lambda: self._edit(key)), ("copy", "Duplicate", lambda: self._dup(sc)), None,
                 ("trash-2", "Delete", lambda: self._delete(key, sc))]
        scene_menu(self.st, key, self, extra).exec(pos)

    def _dup(self, sc):
        scenelib.save_custom(dict(sc, title=sc.get("title", "scene") + " copy"))
        self.st.engine.reload_scenes()
        self.refresh()

    def _delete(self, key, sc):
        if QMessageBox.question(self, "Delete scene", f"Delete “{sc.get('title', key)}”?") == QMessageBox.Yes:
            self.st.ctrl.apply([{"delete_scene": key}])
            if key in self.st.favs:
                self.st.toggle_fav(key)
            self.refresh()


# ---------------------------------------------------------------- Create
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
        self._sig = _Sig()
        self._sig.scene.connect(self._gen_done)
        self._sig.err.connect(self._gen_err)

        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 20)
        v.setSpacing(14)
        top = QHBoxLayout()
        self.heading = label("Create", "h1")
        top.addWidget(self.heading)
        top.addStretch(1)
        self.live = QCheckBox("Show on the strip while editing")
        self.live.setChecked(True)
        self.live.toggled.connect(lambda *_: self._changed())
        top.addWidget(self.live)
        v.addLayout(top)

        aic = Card("Generate with AI", "sparkles", "#f472b6",
                   "Describe a scene. The AI fills in every field below; adjust anything, then save.")
        arow = QHBoxLayout()
        self.ai_text = QLineEdit()
        self.ai_text.setPlaceholderText("e.g. slow ocean waves, teal and deep blue, calm")
        self.ai_text.returnPressed.connect(self.generate)
        arow.addWidget(self.ai_text, 1)
        self.ai_btn = FxButton("Generate with AI", "wand-sparkles", kind="primary")
        self.ai_btn.clicked.connect(self.generate)
        arow.addWidget(self.ai_btn)
        aic.body.addLayout(arow)
        self.ai_err = label("", "error", wrap=True)
        aic.body.addWidget(self.ai_err)
        v.addWidget(aic)

        basics = Card("Scene", "palette", "#a78bfa")
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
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
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        basics.body.addLayout(form)
        self.desc = label("", "muted", wrap=True)
        basics.body.addWidget(self.desc)
        prow = QHBoxLayout()
        prow.addWidget(label("Colours"))
        self.pal_box = QHBoxLayout()
        prow.addLayout(self.pal_box)
        add = FxButton("", "plus", kind="chip", tooltip="Add a colour")
        add.clicked.connect(self._add_color)
        prow.addWidget(add)
        prow.addSpacing(24)
        prow.addWidget(label("Accent / sparkle"))
        self.accent = Swatch("#ffffff", lambda s, h: self._set_accent(h))
        prow.addWidget(self.accent)
        prow.addStretch(1)
        basics.body.addLayout(prow)
        v.addWidget(basics)

        self.paint_box = Card("Paint LEDs", "paintbrush", "#fb923c", "Pick a brush colour, then click or drag on the LEDs above.")
        pb = QHBoxLayout()
        pb.addWidget(label("Brush"))
        self.brush_sw = Swatch(self.brush, lambda s, h: setattr(self, "brush", h))
        pb.addWidget(self.brush_sw)
        for t, fn in (("Fill all", lambda: self._fill(None)), ("Left", lambda: self._fill("left")),
                      ("Top", lambda: self._fill("top")), ("Right", lambda: self._fill("right")),
                      ("Bottom", lambda: self._fill("bottom")), ("From colours", self._from_palette),
                      ("Clear", lambda: self._fill(None, "#000000"))):
            b = FxButton(t, kind="chip")
            b.clicked.connect(fn)
            pb.addWidget(b)
        pb.addStretch(1)
        self.paint_box.body.addLayout(pb)
        v.addWidget(self.paint_box)

        feel = Card("Feel", "sliders-horizontal", "#22d3ee")
        self.sliders = {
            "speed": Slider("Speed", 0, 1, 0.4, lambda x: self._set("speed", x), pct),
            "intensity": Slider("Intensity", 0, 1, 0.5, lambda x: self._set("intensity", x), pct),
            "brightness": Slider("Scene brightness", 0.05, 1, 0.8, lambda x: self._set("brightness", x), pct),
            "background": Slider("Other LEDs (0 = off)", 0, 1, 0, lambda x: self._set("background", x), pct),
            "tail": Slider("Tail / width", 0, 1, 0.3, lambda x: self._set("tail", x), pct),
            "rotate": Slider("Spin painted LEDs", -1, 1, 0, lambda x: self._set("rotate", x), lambda x: f"{x:+.2f}"),
        }
        for s in self.sliders.values():
            feel.body.addWidget(s)
        crow = QHBoxLayout()
        cl = label("Moving lights / bands")
        cl.setFixedWidth(170)
        crow.addWidget(cl)
        self.count = Stepper(1, 8, 1)
        self.count.valueChanged.connect(lambda x: self._set("count", int(x)))
        crow.addWidget(self.count)
        crow.addStretch(1)
        feel.body.addLayout(crow)
        v.addWidget(feel)

        brow = QHBoxLayout()
        self.saved = label("", "muted")
        brow.addWidget(self.saved, 1)
        new = FxButton("New", "plus")
        new.clicked.connect(lambda: self.load(None, None))
        brow.addWidget(new)
        save_new = FxButton("Save as new", "copy")
        save_new.clicked.connect(lambda: self.save(as_new=True))
        brow.addWidget(save_new)
        save = FxButton("Save to Custom", "check", kind="primary")
        save.clicked.connect(lambda: self.save())
        brow.addWidget(save)
        v.addLayout(brow)
        v.addStretch(1)
        self.load(None, None, push=False)

    # ---- AI
    def generate(self):
        text = self.ai_text.text().strip()
        if not text:
            self.ai_err.setText("Type a description first.")
            return
        if not ai_enabled(self.st.engine.cfg["ai"]):
            self.ai_err.setText("AI is off - pick a provider in Settings.")
            return
        self.ai_err.setText("")
        self.ai_btn.set_busy("Generating…")
        cfg_ai = dict(self.st.engine.cfg["ai"])

        def work():
            try:
                self._sig.scene.emit(generate_scene(text, cfg_ai))
            except Exception as e:
                self._sig.err.emit(str(e)[:220])

        threading.Thread(target=work, daemon=True).start()

    def _gen_done(self, sd):
        self.ai_btn.done()
        self.load(sd, None, fresh=True)
        self.saved.setText("✨ Generated - adjust anything, then save")

    def _gen_err(self, msg):
        self.ai_btn.done()
        self.ai_err.setText("⚠ " + msg)

    def tick(self, s):
        on = ai_enabled(self.st.engine.cfg["ai"])
        if self.ai_btn._busy is None:
            self.ai_btn.setEnabled(on)
        self.ai_btn.setToolTip("" if on else "AI is off - pick a provider in Settings")

    # ---- state <-> widgets
    def load(self, sc, key, push=True, fresh=False):
        self._loading = True
        if sc is None:
            sd = dict(self.NEW)
        else:
            sd = dict(sc)
            if not (key and key.startswith("custom:")):
                if not fresh:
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
        for h in self.sd["palette"]:
            self.pal_box.addWidget(Swatch(h, self._pal_pick, self._pal_remove))

    def _swatches(self):
        return [self.pal_box.itemAt(i).widget() for i in range(self.pal_box.count())]

    def _pal_pick(self, sw, h):
        self.sd["palette"][self._swatches().index(sw)] = h
        self._changed()

    def _pal_remove(self, sw):
        if len(self.sd["palette"]) > 1:
            self.sd["palette"].pop(self._swatches().index(sw))
            self._rebuild_palette()
            self._changed()

    def _add_color(self):
        if len(self.sd["palette"]) >= 8:
            return
        from PySide6.QtWidgets import QColorDialog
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
        self.st.preview.paint_mode = paint and self.st.current_page() == "Create"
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
        return (list(self.sd.get("leds") or ["#000000"] * n) + ["#000000"] * n)[:n]

    def paint_led(self, i):
        if self.sd["motion"] == "paint":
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
        cols = Palette(self.sd["palette"])(self.st.engine.layout.u, cyclic=True)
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


# ---------------------------------------------------------------- Screen
class ScreenPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        eng, ap = st.engine, st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 20)
        v.setSpacing(14)
        v.addWidget(label("Screen sync", "h1"))

        mode = Card("Mode", "monitor", "#22d3ee")
        row = QHBoxLayout()
        self.modes = Group(lambda k: (self.modes.set_active(k), ap([{"scene": k}])))
        for t, k, ic, c in QUICK[:6]:
            if k != "music":
                row.addWidget(self.modes.add(k, FxButton(t, ic, c)))
        row.addStretch(1)
        mode.body.addLayout(row)
        v.addWidget(mode)

        feel = Card("Movie feel", "clapperboard", "#fbbf24",
                    "Ambient = calm, follows the picture. Action = gunshots and explosions anywhere on screen flash "
                    "the whole strip instantly.")
        frow = QHBoxLayout()
        self.feel = Group(lambda k: ap([{"movie_style": k}, {"screen_style": k}] if eng.scene_name == "movie"
                                       else [{"movie_style": k}]))
        frow.addWidget(self.feel.add("ambient", FxButton("Ambient", "waves", "#60a5fa")))
        frow.addWidget(self.feel.add("action", FxButton("Action", "zap", "#fb923c")))
        frow.addStretch(1)
        feel.body.addLayout(frow)
        feel.body.addWidget(Slider("Flash strength", 0, 1, eng.look.get("flash", 0.8),
                                   lambda x: ap([{"flash": x, "preview": True}]), pct))
        v.addWidget(feel)

        resp = Card("Response", "gauge", "#a78bfa", "How fast the lights follow the picture.")
        rrow = QHBoxLayout()
        self.resp = Group(lambda k: ap([{"smoothing": k}]))
        for k, t in (("soft", "Soft (cinematic)"), ("normal", "Normal"), ("instant", "Instant (gaming)")):
            rrow.addWidget(self.resp.add(k, FxButton(t)))
        rrow.addStretch(1)
        resp.body.addLayout(rrow)
        resp.body.addWidget(Slider("Colour saturation", 0.5, 2.0, eng.look["saturation"],
                                   lambda x: ap([{"saturation": x, "preview": True}]), lambda x: f"{x:.2f}x"))
        resp.body.addWidget(Slider("Edge depth", 0.05, 0.30, eng.cfg["capture"]["depth"], self._depth,
                                   lambda x: f"{round(x * 100)}%"))
        v.addWidget(resp)

        pic = Card("Picture", "scan-line", "#34d399")
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        self.aspect = QComboBox()
        for t, k in (("Detect automatically", "auto"), ("21:9 movie (bars top & bottom)", "21:9"),
                     ("4:3 (bars left & right)", "4:3"), ("16:9 (no crop)", "16:9"), ("Off - use the whole screen", "off")):
            self.aspect.addItem(t, k)
        c = eng.cfg["capture"]
        self.aspect.setCurrentIndex(max(0, self.aspect.findData(c.get("aspect", "auto") if c.get("letterbox", True) else "off")))
        self.aspect.currentIndexChanged.connect(self._aspect)
        self.monitor = QComboBox()
        self.monitor.addItem("Primary monitor (automatic)", ("primary", None))
        try:
            from .capture import list_monitors
            for m in list_monitors():
                self.monitor.addItem(f"{m['name']}  ·  {m['width']}x{m['height']}{'  ·  primary' if m['primary'] else ''}"
                                     f"  ·  {m['device']}", (m["device"], m["name"]))
        except Exception:
            pass
        for i in range(self.monitor.count()):
            dev, name = self.monitor.itemData(i)
            if dev == c.get("monitor", "primary") or (c.get("monitor_name") and name == c.get("monitor_name")):
                self.monitor.setCurrentIndex(i)
                break
        self.monitor.currentIndexChanged.connect(lambda *_: eng.set_capture_monitor(*self.monitor.currentData()))
        g.addWidget(label("Movie black bars"), 0, 0)
        g.addWidget(self.aspect, 0, 1)
        g.addWidget(label("Monitor"), 1, 0)
        g.addWidget(self.monitor, 1, 1)
        g.setColumnStretch(1, 1)
        pic.body.addLayout(g)
        v.addWidget(pic)

        auto = Card("Auto Movie / Gaming", "sparkles", "#f472b6",
                    "While you're in screen sync: a fullscreen browser or video player switches to Movie, any other "
                    "fullscreen app switches to Gaming. Your settings come back when you leave fullscreen.")
        self.auto_on = QCheckBox("Switch automatically")
        self.auto_on.setChecked(bool(eng.cfg["auto"].get("enabled")))
        self.auto_on.toggled.connect(lambda on: self._auto("enabled", on))
        self.auto_games = QCheckBox("Treat other fullscreen apps as games")
        self.auto_games.setChecked(bool(eng.cfg["auto"].get("games", True)))
        self.auto_games.toggled.connect(lambda on: self._auto("games", on))
        auto.body.addWidget(self.auto_on)
        auto.body.addWidget(self.auto_games)
        v.addWidget(auto)
        self.info = label("", "muted", wrap=True)
        v.addWidget(self.info)
        v.addStretch(1)

    def _auto(self, k, on):
        self.st.engine.cfg["auto"][k] = bool(on)
        self.st.engine.cfg.save_soon()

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
        self.modes.set_active(current_key(s) if s["mode"] == "screen" else None)
        self.feel.set_active(s["movie_style"])
        self.resp.set_active(s["smoothing"])
        cap = s.get("capture") or {}
        self.info.setText(f"Capture: {cap.get('output') or '-'} on {cap.get('adapter') or '-'}"
                          f"{' · running' if cap.get('running') else ' · idle'}"
                          + (f" · {cap.get('note')}" if cap.get("note") else "")
                          + (f" · {cap.get('error')}" if cap.get("error") else "")
                          + (f" · auto: {s['auto']}" if s.get("auto") else "")
                          + "\nLED layout: " + ", ".join(f"{side} {n}" for side, n in s.get("layout", [])))


# ---------------------------------------------------------------- Music
class MusicPage(QWidget):
    def __init__(self, st):
        super().__init__()
        self.st = st
        ap = st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 20)
        v.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("Music sync", "h1"))
        top.addStretch(1)
        mv = FxButton("Music video mode", "monitor-play", "#f472b6", tooltip="Screen colours + beat reaction")
        mv.clicked.connect(lambda: ap([{"scene": "music video"}]))
        top.addWidget(mv)
        v.addLayout(top)
        v.addWidget(label("Reacts to whatever your speakers or headphones play: brightness follows the loudness and "
                          "every beat flashes. Presets include Ambit's Pop, Rock, Folk, Electronic, Jazz and "
                          "Absolute Music. For music videos, Music video mode mixes the screen's colours with the beat.",
                          "muted", wrap=True))
        self.grid = SceneGrid()
        self.grid.picked.connect(lambda k: ap([{"scene": k}]))
        self.grid.menu_requested.connect(lambda k, pos: scene_menu(st, k, self).exec(pos))
        items = [(k, sc) for k, sc in st.engine.scenes.items() if sc.get("type") == "music"]
        items.sort(key=lambda kv: (kv[1].get("source") != "halo", kv[1].get("title")))
        self.grid.set_scenes(items, set(st.favs))
        self.grid.setFixedHeight(250)
        v.addWidget(self.grid)
        sty = Card("Style", "audio-lines", "#34d399")
        srow = QHBoxLayout()
        self.style = Group(lambda k: ap([{"mode": "music", "style": k}]))
        for k, ic in (("spectrum", "audio-lines"), ("pulse", "heart"), ("vu", "gauge"), ("random", "sparkles")):
            srow.addWidget(self.style.add(k, FxButton(MUSIC_STYLES[k].split(":")[0], ic, "#34d399")))
        srow.addStretch(1)
        sty.body.addLayout(srow)
        sty.body.addWidget(Slider("Sensitivity", 0, 1, st.engine.cfg["music"]["sensitivity"],
                                  lambda x: ap([{"music_sensitivity": x, "preview": True}]), pct))
        self.info = label("", "muted")
        sty.body.addWidget(self.info)
        v.addWidget(sty)
        v.addStretch(1)

    def tick(self, s):
        self.style.set_active(self.st.engine.state.get("music_style") if s["mode"] == "music" else None)
        self.info.setText("Listening to your speakers" if s["music_alive"] else "Not listening (start a music scene)")


# ---------------------------------------------------------------- Settings
class SettingsPage(QWidget):
    def __init__(self, st, autostart_get, autostart_set):
        super().__init__()
        self.st = st
        cfg, eng, ap = st.engine.cfg, st.engine, st.ctrl.apply
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 18, 26, 20)
        v.setSpacing(14)
        v.addWidget(label("Settings", "h1"))
        grid = QGridLayout()
        grid.setSpacing(14)

        look = Card("Appearance", "palette", "#f472b6", "Pick a theme. It changes instantly.")
        trow = QHBoxLayout()
        self.themes = Group(lambda k: st.apply_theme(k))
        for k in themes.ORDER:
            trow.addWidget(self.themes.add(k, ThemeCard(themes.tokens(k))))
        trow.addStretch(1)
        look.body.addLayout(trow)
        tint = QCheckBox("Tint the app with the strip's current colour")
        tint.setChecked(bool(cfg["ui"].get("tint")))
        tint.toggled.connect(lambda on: self._ui("tint", on))
        anim = QCheckBox("Animated background")
        anim.setChecked(bool(cfg["ui"].get("animate", True)))
        anim.toggled.connect(lambda on: self._ui("animate", on))
        mica = QCheckBox("Windows theme: see-through Mica backdrop (experimental)")
        mica.setChecked(bool(cfg["ui"].get("mica")))
        mica.toggled.connect(lambda on: self._ui("mica", on))
        look.body.addWidget(tint)
        look.body.addWidget(anim)
        look.body.addWidget(mica)
        grid.addWidget(look, 0, 0, 1, 2)

        smart = Card("Smart modes", "sparkles", "#a78bfa", "Automatic switching and how films feel.")
        a1 = QCheckBox("Auto Movie / Gaming when something goes fullscreen")
        a1.setChecked(bool(cfg["auto"].get("enabled")))
        a1.toggled.connect(lambda on: self._cfg("auto", "enabled", on))
        a2 = QCheckBox("Treat other fullscreen apps as games")
        a2.setChecked(bool(cfg["auto"].get("games", True)))
        a2.toggled.connect(lambda on: self._cfg("auto", "games", on))
        smart.body.addWidget(a1)
        smart.body.addWidget(a2)
        mrow = QHBoxLayout()
        mrow.addWidget(label("Movie feel"))
        self.feel = Group(lambda k: ap([{"movie_style": k}]))
        mrow.addWidget(self.feel.add("ambient", FxButton("Ambient", "waves", "#60a5fa", kind="chip")))
        mrow.addWidget(self.feel.add("action", FxButton("Action", "zap", "#fb923c", kind="chip")))
        mrow.addStretch(1)
        smart.body.addLayout(mrow)
        grid.addWidget(smart, 1, 0)

        perf = Card("Performance mode", "leaf", "#34d399", "Low-power still light for focused work.")
        self.perf_on = QCheckBox("Performance mode on")
        self.perf_on.toggled.connect(lambda on: ap([{"performance": on}]))
        perf.body.addWidget(self.perf_on)
        prow = QHBoxLayout()
        prow.addWidget(label("Light"))
        self.perf_scene = QComboBox()
        for t, k in PERF:
            self.perf_scene.addItem(t, k)
        self.perf_scene.setCurrentIndex(max(0, self.perf_scene.findData(cfg["performance"].get("scene", "warm"))))
        self.perf_scene.currentIndexChanged.connect(
            lambda *_: ap([{"performance": eng.perf, "performance_scene": self.perf_scene.currentData()}])
            if eng.perf else self._cfg("performance", "scene", self.perf_scene.currentData()))
        prow.addWidget(self.perf_scene, 1)
        perf.body.addLayout(prow)
        grid.addWidget(perf, 1, 1)

        colour = Card("Light & colour", "sun", "#fbbf24", "Fine-tune how the strip renders colour.")
        colour.body.addWidget(Slider("Warmth", -1, 1, eng.look["warmth"], lambda x: ap([{"warmth": x, "preview": True}]),
                                     lambda x: f"{x:+.2f}", name_w=130))
        colour.body.addWidget(Slider("LED gamma", 1.0, 3.0, eng.look["gamma"], self._gamma, lambda x: f"{x:.2f}", name_w=130))
        for i, ch in enumerate("RGB"):
            colour.body.addWidget(Slider(f"White balance {ch}", 0.5, 1.0, eng.look["white_balance"][i],
                                         lambda x, i=i: self._wb(i, x), pct, name_w=130))
        grid.addWidget(colour, 2, 0)

        aic = Card("AI assistant", "bot", "#60a5fa", "Used for creative commands and Generate with AI.")
        a = cfg["ai"]
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        self.provider = QComboBox()
        for t, k in (("Claude Code (your Claude Pro)", "claude_code"), ("OpenAI / ChatGPT API key", "openai"),
                     ("Ollama (offline, free)", "ollama"), ("Off", "none")):
            self.provider.addItem(t, k)
        self.provider.setCurrentIndex(max(0, self.provider.findData(a["provider"])))
        self.provider.currentIndexChanged.connect(lambda *_: self._cfg("ai", "provider", self.provider.currentData()))
        g.addWidget(label("Provider"), 0, 0)
        g.addWidget(self.provider, 0, 1)
        key = QLineEdit(a.get("openai_api_key", ""))
        key.setEchoMode(QLineEdit.Password)
        key.setPlaceholderText("sk-...")
        key.editingFinished.connect(lambda: self._cfg("ai", "openai_api_key", key.text().strip()))
        g.addWidget(label("OpenAI key"), 1, 0)
        g.addWidget(key, 1, 1)
        for row, (t, k) in enumerate((("OpenAI model", "openai_model"), ("Claude model", "claude_model"),
                                      ("Ollama model", "ollama_model")), start=2):
            e = QLineEdit(str(a.get(k, "")))
            e.editingFinished.connect(lambda e=e, k=k: self._cfg("ai", k, e.text().strip()))
            g.addWidget(label(t), row, 0)
            g.addWidget(e, row, 1)
        g.setColumnStretch(1, 1)
        aic.body.addLayout(g)
        grid.addWidget(aic, 2, 1)

        lampc = Card("Bluetooth room lamp", "lightbulb", "#f59e0b",
                     "Your LEDDMX lamp copies the strip: films, music, scenes and power.")
        self.lamp_on = QCheckBox("Room lamp follows Halo")
        self.lamp_on.setChecked(bool(cfg["lamp"].get("enabled")))
        self.lamp_on.toggled.connect(lambda on: ap([{"lamp": on}]))
        lampc.body.addWidget(self.lamp_on)
        zrow = QHBoxLayout()
        zrow.addWidget(label("Copy the colour from"))
        self.lamp_zone = QComboBox()
        for t, k in (("The whole strip", "all"), ("Top edge", "top"), ("Left edge", "left"),
                     ("Right edge", "right"), ("Bottom edge", "bottom")):
            self.lamp_zone.addItem(t, k)
        self.lamp_zone.setCurrentIndex(max(0, self.lamp_zone.findData(cfg["lamp"].get("zone", "all"))))
        self.lamp_zone.currentIndexChanged.connect(lambda *_: ap([{"lamp_zone": self.lamp_zone.currentData()}]))
        zrow.addWidget(self.lamp_zone, 1)
        lampc.body.addLayout(zrow)
        self.lamp_info = label("", "muted", wrap=True)
        lampc.body.addWidget(self.lamp_info)
        grid.addWidget(lampc, 3, 0, 1, 2)

        dev = Card("Startup & device", "power", "#94a3b8")
        auto = QCheckBox("Start MITSUKO Halo with Windows (in the tray)")
        auto.setChecked(autostart_get())
        auto.toggled.connect(autostart_set)
        dev.body.addWidget(auto)
        amb = QCheckBox("Close Ambit automatically when Halo starts")
        amb.setChecked(bool(cfg["close_ambit"]))
        amb.toggled.connect(lambda on: (cfg.data.__setitem__("close_ambit", bool(on)), cfg.save_soon()))
        dev.body.addWidget(amb)
        hrow = QHBoxLayout()
        hrow.addWidget(label("Search hotkey (applies after restart)"))
        hk = QLineEdit(cfg["hotkey"])
        hk.editingFinished.connect(lambda: (cfg.data.__setitem__("hotkey", hk.text().strip().lower()), cfg.save_soon()))
        hrow.addWidget(hk, 1)
        dev.body.addLayout(hrow)
        self.dev = label("", "muted", wrap=True)
        dev.body.addWidget(self.dev)
        brow = QHBoxLayout()
        corner = FxButton("Check LED corners (20 s)", "scan-line", "#22d3ee",
                          tooltip="At every corner: one red and one green LED, one on each side.")
        corner.clicked.connect(lambda: eng.corner_test(20))
        brow.addWidget(corner)
        b1 = FxButton("Settings folder", "folder-open", "#fbbf24")
        b1.clicked.connect(lambda: os.startfile(str(APP_DIR)))
        brow.addWidget(b1)
        b2 = FxButton("Custom scenes folder", "folder-open", "#fbbf24")
        b2.clicked.connect(lambda: os.startfile(str(scenelib.CUSTOM_DIR)))
        brow.addWidget(b2)
        brow.addStretch(1)
        dev.body.addLayout(brow)
        grid.addWidget(dev, 4, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        v.addStretch(1)

    def _ui(self, k, on):
        self.st.engine.cfg["ui"][k] = bool(on)
        self.st.engine.cfg.save_soon()
        self.st.apply_theme()

    def _cfg(self, section, k, val):
        self.st.engine.cfg[section][k] = val
        self.st.engine.cfg.save_soon()

    def _gamma(self, x):
        self.st.engine.look["gamma"] = round(x, 2)
        self.st.engine.cfg.save_soon()

    def _wb(self, i, x):
        wb = list(self.st.engine.look["white_balance"])
        wb[i] = round(x, 3)
        self.st.engine.look["white_balance"] = wb
        self.st.engine.cfg.save_soon()

    def tick(self, s):
        self.themes.set_active(self.st.engine.cfg["ui"].get("theme", "halo"))
        self.feel.set_active(s["movie_style"])
        self.perf_on.blockSignals(True)
        self.perf_on.setChecked(s["performance"])
        self.perf_on.blockSignals(False)
        lamp = s.get("lamp") or {}
        self.lamp_on.blockSignals(True)
        self.lamp_on.setChecked(bool(lamp.get("enabled")))
        self.lamp_on.blockSignals(False)
        if not lamp.get("enabled"):
            self.lamp_info.setText("Off. The lamp can still be used from its own app.")
        elif lamp.get("status") == "connected":
            self.lamp_info.setText(f"Connected to {lamp.get('name')} · now showing rgb{tuple(lamp.get('rgb', []))}")
        else:
            self.lamp_info.setText(lamp.get("note") or lamp.get("status", ""))
        info = self.st.engine.device.info or {}
        self.dev.setText(f"Strip: {s['device']} on {s['port'] or '-'} · {info.get('led_count', '?')} LEDs · "
                         f"layout {', '.join(f'{a} {b}' for a, b in s.get('layout', []))} · {s['fps']:.0f} updates/s")


# ---------------------------------------------------------------- main window
class Studio(QMainWindow):
    PAGES = tuple(n for n, _, _ in NAV)

    def __init__(self, engine, ctrl, app_icon, autostart_get, autostart_set):
        super().__init__()
        self.engine, self.ctrl = engine, ctrl
        self.setWindowTitle("MITSUKO Halo")
        self.setWindowIcon(app_icon)
        self.setAttribute(Qt.WA_TranslucentBackground)      # lets the Windows theme show Mica
        self.resize(1240, 900)
        self._tint = None
        self.root = RootBackground()
        h = QHBoxLayout(self.root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(200)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 18, 0, 14)
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 0, 10, 10)
        logo = QLabel()
        lp = QPixmap(str(ASSETS / "halo.png"))
        logo.setPixmap(lp.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(logo)
        bt = QVBoxLayout()
        bt.setSpacing(0)
        bt.addWidget(label("MITSUKO", "brand"))
        bt.addWidget(label("Halo", "brand2"))
        brand.addLayout(bt)
        brand.addStretch(1)
        sv.addLayout(brand)
        self.side = QListWidget()
        self.side.setObjectName("nav")
        self.side.setFocusPolicy(Qt.NoFocus)
        self.side.setIconSize(QSize(20, 20))
        self.side.setCursor(Qt.PointingHandCursor)
        for name, _, _ in NAV:
            self.side.addItem(QListWidgetItem(name))
        sv.addWidget(self.side, 1)
        self.foot = label("", "muted", wrap=True)
        self.foot.setContentsMargins(18, 0, 12, 0)
        sv.addWidget(self.foot)
        h.addWidget(side)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.preview = LedPreview(engine.layout, self._preview_source)
        right.addWidget(self.preview)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        self.setCentralWidget(self.root)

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
            self.stack.addWidget(page_scroll(w) if p not in ("Scenes", "Custom") else w)
        self.side.currentRowChanged.connect(self._page)
        self.side.setCurrentRow(0)
        self.preview.led_pressed.connect(self.pages["Create"].paint_led)

        self._custom_sig = None
        self.apply_theme()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(600)
        self.tint_timer = QTimer(self)
        self.tint_timer.timeout.connect(self._tint_tick)
        self.tint_timer.start(4000)
        self._tick(force=True)

    # ---- favourites
    @property
    def favs(self):
        return self.engine.cfg.data.setdefault("favourites", [])

    def toggle_fav(self, key):
        f = self.favs
        f.remove(key) if key in f else f.append(key)
        self.engine.cfg.save_soon()
        for p in ("Scenes", "Custom"):
            self.pages[p].refresh()
        self.pages["Home"].refresh_favs()

    # ---- theme
    def apply_theme(self, name=None):
        ui = self.engine.cfg["ui"]
        if name:
            ui["theme"] = name
            self.engine.cfg.save_soon()
        t = themes.tokens(ui.get("theme", "halo"), tint=self._tint if ui.get("tint") else None)
        CURRENT["t"] = t
        self.setStyleSheet(themes.stylesheet(t))
        self.root.mica = bool(ui.get("mica"))
        self.root.set_theme(t, ui.get("animate", True))
        themes.apply_window_effects(self, t, self.root.mica)
        for i, (_, ic, c) in enumerate(NAV):
            self.side.item(i).setIcon(icon(ic, icon_color(c), 20))
        for b in self.findChildren(FxButton):
            b.refresh_icon()
            if b.isChecked():
                b._on_toggle(True)
        for c in self.findChildren(Card):
            c.refresh_icon()
        for tc in self.findChildren(ThemeCard):
            tc.update()

    def _tint_tick(self):
        if not self.engine.cfg["ui"].get("tint") or not self.isVisible():
            return
        r, g, b = (float(x) for x in self.engine.out.mean(axis=0))
        m = max(r, g, b)
        if m < 8:
            return
        new = "#%02x%02x%02x" % (int(r * 255 / m), int(g * 255 / m), int(b * 255 / m))
        if self._tint is None or sum(abs(int(new[i:i + 2], 16) - int(self._tint[i:i + 2], 16)) for i in (1, 3, 5)) > 70:
            self._tint = new
            self.apply_theme()

    # ---- pages
    def current_page(self):
        r = self.side.currentRow()
        return self.PAGES[r] if 0 <= r < len(self.PAGES) else ""

    def _page(self, i):
        self.stack.setCurrentIndex(i)
        self.preview.paint_mode = self.PAGES[i] == "Create" and self.pages["Create"].sd["motion"] == "paint"

    def _preview_source(self):
        ed = self.pages.get("Create") if hasattr(self, "pages") else None
        if ed is not None and self.current_page() == "Create" and not ed.live.isChecked():
            return ed.local_frame()
        return self.engine.out

    def edit(self, sc, key):
        self.pages["Create"].load(sc, key)
        self.side.setCurrentRow(self.PAGES.index("Create"))

    def _tick(self, force=False):
        if not force and not self.isVisible():
            return
        s = self.engine.snapshot()
        for name in ("Home", "Custom", "Create", "Screen", "Music", "Settings"):
            self.pages[name].tick(s)
        perf = s["performance"]
        self.preview.set_interval(250 if perf else 33)
        self.root.animate = bool(self.engine.cfg["ui"].get("animate", True)) and not perf
        dot = {"connected": "● connected", "busy": "● busy", "disconnected": "○ not found"}.get(s["device"], "")
        self.foot.setText(f"{dot}\n{s['scene_title'] or '-'}" + ("\nPerformance mode" if perf else ""))
        sig = tuple(sorted(k for k in self.engine.scenes if k.startswith("custom:")))
        if sig != self._custom_sig:
            self._custom_sig = sig
            self.pages["Custom"].refresh()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def showEvent(self, e):
        super().showEvent(e)
        if CURRENT["t"]:
            themes.apply_window_effects(self, CURRENT["t"], bool(self.engine.cfg["ui"].get("mica")))

    def snapshot(self, page, path):
        """Render this window (not the screen) to a PNG - used for testing the UI.
        "Settings@bottom" scrolls the page to the end first."""
        page, _, where = page.partition("@")
        if page in self.PAGES:
            self.side.setCurrentRow(self.PAGES.index(page))
        if page.startswith("theme:"):
            self.apply_theme(page.split(":", 1)[1])

        def grab():
            sa = self.stack.currentWidget()
            if where == "bottom" and isinstance(sa, QScrollArea):
                sa.verticalScrollBar().setValue(sa.verticalScrollBar().maximum())
            QTimer.singleShot(150, lambda: self.grab().save(path))

        QTimer.singleShot(350, grab)

    def closeEvent(self, e):           # keep running in the tray
        e.ignore()
        self.hide()
