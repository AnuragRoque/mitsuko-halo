"""Tray icon + Spotlight-style command bar (PySide6)."""
import ctypes
import logging
import os
import pathlib
import sys
import threading
import winreg

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import scenes as scenelib
from .config import APP_DIR
from .hotkey import HotkeyThread
from .server import ApiServer
from .studio import Studio

log = logging.getLogger("halo.ui")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

STYLE = """
#card { background: rgb(22, 22, 28); border: 1px solid rgb(58, 58, 68); border-radius: 16px; }
QLineEdit { background: transparent; border: none; color: #f2f2f5; font-size: 21px; padding: 8px 4px;
            selection-background-color: #5b5bd6; font-family: 'Segoe UI'; }
QListWidget { background: transparent; border: none; color: #c9c9d1; font-size: 14px; outline: 0;
              font-family: 'Segoe UI'; }
QListWidget::item { padding: 7px 10px; border-radius: 8px; }
QListWidget::item:selected { background: rgba(255, 255, 255, 28); color: #ffffff; }
#status { color: #8b8b96; font-size: 12px; padding: 2px 6px; font-family: 'Segoe UI'; }
#dot { font-size: 20px; padding-left: 6px; }
"""


class Bridge(QObject):
    show_bar = Signal()
    open_studio = Signal()
    snapshot = Signal(str, str)
    quit_req = Signal()
    ai_done = Signal(bool, str)


def _vivid(rgb):
    r, g, b = rgb
    m = max(r, g, b)
    if m < 6:
        return QColor(95, 95, 110)
    k = 255.0 / m
    return QColor(int(r * k), int(g * k), int(b * k))


def make_icon(rgb, power=True):
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = _vivid(rgb) if power else QColor(80, 80, 92)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(col.red(), col.green(), col.blue(), 80))
    p.drawEllipse(2, 2, 60, 60)
    p.setBrush(col)
    p.drawEllipse(12, 12, 40, 40)
    p.setBrush(QColor(18, 18, 22))
    p.drawEllipse(23, 23, 18, 18)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- autostart
def _autostart_cmd():
    pyw = pathlib.Path(sys.executable).with_name("pythonw.exe")
    script = pathlib.Path(__file__).resolve().parents[1] / "run.pyw"
    return f'"{pyw}" "{script}" --tray'


def is_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "Halo")
            return True
    except OSError:
        return False


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "Halo", 0, winreg.REG_SZ, _autostart_cmd())
        else:
            try:
                winreg.DeleteValue(k, "Halo")
            except OSError:
                pass


# ---------------------------------------------------------------- command bar
class CommandBar(QWidget):
    def __init__(self, ctrl, bridge, hotkey_label):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ctrl = ctrl
        self.bridge = bridge
        self.hotkey_label = hotkey_label
        self._sugs = []
        self._busy = False
        self._was_active = False
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 8, 14, 10)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.dot = QLabel("●")
        self.dot.setObjectName("dot")
        top.addWidget(self.dot)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("warm 40%  ·  movie  ·  forest  ·  music  ·  surprise me")
        top.addWidget(self.edit, 1)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.list)
        self.status = QLabel("")
        self.status.setObjectName("status")
        lay.addWidget(self.status)
        self.setFixedWidth(660)
        self.edit.textChanged.connect(self.refresh)
        self.edit.installEventFilter(self)
        self.list.itemClicked.connect(lambda it: self.accept(self.list.row(it)))
        bridge.ai_done.connect(self._ai_done)

    def set_dot(self, rgb):
        c = _vivid(rgb)
        self.dot.setStyleSheet(f"color: rgb({c.red()},{c.green()},{c.blue()});")

    def _state_line(self):
        s = self.ctrl.engine.snapshot()
        what = s.get("scene_title") or "-"
        dev = {"connected": f"strip on {s['port']}", "busy": "strip busy (Ambit open?)"}.get(s["device"], "strip not found")
        ai = "AI on" if self.ctrl.ai_enabled else "AI off"
        return f"{'On' if s['power'] else 'Off'} · {str(what).title()} · {round(s['brightness'] * 100)}% · {dev} · {ai}" \
               f"     ↵ apply   ⇧↵ ask AI   Esc close"

    def show_bar(self):
        if self.isVisible():
            self.hide()
            return
        self.edit.clear()
        self.status.setText(self._state_line())
        self.refresh()
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        self.adjustSize()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() + int(g.height() * 0.22))
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
        except Exception:
            pass
        self.edit.setFocus()

    def refresh(self):
        self._sugs = self.ctrl.suggest(self.edit.text())
        self.list.clear()
        for s in self._sugs:
            prefix = "✨  " if s.kind == "ai" else ""
            self.list.addItem(QListWidgetItem(prefix + s.title + (f"     {s.subtitle}" if s.subtitle else "")))
        if self._sugs:
            self.list.setCurrentRow(0)
        row_h = self.list.sizeHintForRow(0) if self._sugs else 0
        self.list.setFixedHeight(len(self._sugs) * max(row_h, 30) + 2 * self.list.frameWidth() + 4)
        self.adjustSize()

    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k == Qt.Key_Escape:
                self.hide()
                return True
            if k in (Qt.Key_Down, Qt.Key_Up) and self._sugs:
                r = self.list.currentRow() + (1 if k == Qt.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(len(self._sugs) - 1, r)))
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                if ev.modifiers() & Qt.ShiftModifier:
                    self.ask_ai()
                else:
                    self.accept(self.list.currentRow())
                return True
        return super().eventFilter(obj, ev)

    def accept(self, row):
        if 0 <= row < len(self._sugs):
            s = self._sugs[row]
            if s.kind == "ai":
                self.ask_ai()
                return
            self._done(True, self.ctrl.apply(s.actions))
            return
        text = self.edit.text().strip()
        if text:
            ok, label = self.ctrl.run_text(text, allow_ai=False)
            if ok:
                self._done(True, label)
            elif self.ctrl.ai_enabled:
                self.ask_ai()
            else:
                self.status.setText("⚠ " + label)

    def _done(self, ok, label):
        self.status.setText(("✓ " if ok else "⚠ ") + label)
        if ok:
            QTimer.singleShot(450, self.hide)

    def ask_ai(self):
        text = self.edit.text().strip()
        if not text or self._busy:
            return
        if not self.ctrl.ai_enabled:
            self.status.setText("⚠ AI is off - set ai.provider in config.json")
            return
        self._busy = True
        self.status.setText("✨ Thinking…")

        def work():
            ok, label = self.ctrl.ask_ai(text)
            self.bridge.ai_done.emit(ok, label)

        threading.Thread(target=work, daemon=True).start()

    def _ai_done(self, ok, label):
        self._busy = False
        self.status.setText(("✨ " if ok else "⚠ ") + label)
        if ok:
            QTimer.singleShot(1200, self.hide)

    def changeEvent(self, ev):
        if ev.type() == QEvent.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and not self._busy:     # only hide after it really had focus
                QTimer.singleShot(0, self.hide)
        super().changeEvent(ev)

    def hideEvent(self, ev):
        self._was_active = False
        super().hideEvent(ev)


# ---------------------------------------------------------------- tray
class Tray(QObject):
    def __init__(self, engine, ctrl, bar, studio, hotkey_label, quit_cb):
        super().__init__()
        self.engine, self.ctrl, self.bar, self.hotkey_label, self.quit_cb = engine, ctrl, bar, hotkey_label, quit_cb
        self.studio = studio
        self.tray = QSystemTrayIcon(make_icon((120, 110, 255)))
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._rebuild)
        self._rebuild()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.tray.show()
        self._last_rgb = None
        self.timer = QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(400)

    def _activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.studio.show_window()

    def _add(self, menu, text, fn, checked=None):
        a = menu.addAction(text)
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(checked)
        a.triggered.connect(lambda *_: fn())
        return a

    def _rebuild(self):
        m, s, ap = self.menu, self.engine.snapshot(), self.ctrl.apply
        m.clear()
        self._add(m, "Open Halo", self.studio.show_window)
        self._add(m, f"Search / command…\t{self.hotkey_label}", self.bar.show_bar)
        m.addSeparator()
        self._add(m, "Lights on", lambda: ap([{"power": not s["power"]}]), s["power"])
        self._add(m, "Screen sync", lambda: ap([{"scene": "screen"}]), s["mode"] == "screen" and not s["scene"])
        self._add(m, "Movie", lambda: ap([{"scene": "movie"}]), s["scene"] == "movie")
        self._add(m, "Gaming", lambda: ap([{"scene": "gaming"}]), s["scene"] == "gaming")
        self._add(m, "Music sync", lambda: ap([{"scene": "music"}]), s["mode"] == "music")
        self._add(m, "Music video", lambda: ap([{"scene": "music video"}]), s["scene"] == "music video")
        self._add(m, "Performance mode", lambda: ap([{"performance": not s["performance"]}]), s["performance"])
        self._add(m, "Auto Movie / Gaming", self._toggle_auto, bool(self.engine.cfg["auto"].get("enabled")))
        scenes = m.addMenu("Scenes")
        by_cat = {}
        for key, sc in self.engine.scenes.items():
            if sc.get("source") != "custom" and sc.get("type", "dynamic") != "screen":
                by_cat.setdefault(sc.get("category", "Other"), []).append((sc.get("title", key), key))
        for cat in scenelib.categories(self.engine.scenes):
            if cat in by_cat:
                sub = scenes.addMenu(cat)
                for title, key in sorted(by_cat[cat]):
                    self._add(sub, title, lambda k=key: ap([{"scene": k}]), s["scene"] == key)
        scenes.addSeparator()
        self._add(scenes, "Surprise me", lambda: ap([{"random": True}]))
        custom = m.addMenu("Custom")
        mine = sorted((sc.get("title", k), k) for k, sc in self.engine.scenes.items() if sc.get("source") == "custom")
        for title, key in mine:
            self._add(custom, title, lambda k=key: ap([{"scene": k}]), s["scene"] == key)
        if not mine:
            custom.addAction("(none yet - create one in Halo)").setEnabled(False)
        br = m.addMenu("Brightness")
        for v in (10, 25, 50, 75, 100):
            self._add(br, f"{v}%", lambda v=v: ap([{"brightness": v / 100}]), round(s["brightness"] * 100) == v)
        rs = m.addMenu("Screen response")
        for v in ("soft", "normal", "instant"):
            self._add(rs, v.title(), lambda v=v: ap([{"smoothing": v}]), s["smoothing"] == v)
        m.addSeparator()
        self._add(m, "Start with Windows", lambda: set_autostart(not is_autostart()), is_autostart())
        self._add(m, "Open settings folder", lambda: os.startfile(str(APP_DIR)))
        self._add(m, "Quit Halo (lights off)", self.quit_cb)

    def _toggle_auto(self):
        a = self.engine.cfg["auto"]
        a["enabled"] = not a.get("enabled")
        self.engine.cfg.save_soon()

    def _tick(self):
        s = self.engine.snapshot()
        rgb = tuple(s["avg_rgb"])
        key = (rgb, s["power"])
        if key != self._last_rgb and (self._last_rgb is None or
                                      sum(abs(a - b) for a, b in zip(rgb, self._last_rgb[0])) > 6
                                      or s["power"] != self._last_rgb[1]):
            self.tray.setIcon(make_icon(rgb, s["power"]))
            self.bar.set_dot(rgb)
            self._last_rgb = key
        dev = {"connected": s["port"], "busy": "strip busy"}.get(s["device"], "no strip")
        what = s.get("scene_title") or "-"
        self.tray.setToolTip(f"MITSUKO Halo · {what} · {round(s['brightness'] * 100)}% · {dev}"
                             + (" · performance mode" if s.get("performance") else ""))


# ---------------------------------------------------------------- entry
def run_ui(engine, ctrl, cfg, show_window=True):
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("MITSUKO Halo")
    app_icon = QIcon(str(pathlib.Path(__file__).with_name("assets") / "halo.ico"))
    app.setWindowIcon(app_icon)
    bridge = Bridge()
    combo = cfg["hotkey"]
    label = "+".join(p.capitalize() for p in combo.split("+"))
    bar = CommandBar(ctrl, bridge, label)
    bridge.show_bar.connect(bar.show_bar)
    studio = Studio(engine, ctrl, app_icon, is_autostart, set_autostart)
    bridge.open_studio.connect(studio.show_window)
    bridge.snapshot.connect(studio.snapshot)

    hk = HotkeyThread(combo, bridge.show_bar.emit)
    hk.start()
    api = ApiServer(ctrl, cfg["api_port"], on_show=bridge.show_bar.emit, on_quit=bridge.quit_req.emit,
                    on_open=bridge.open_studio.emit, on_snapshot=bridge.snapshot.emit)
    api.start()

    def quit_app():
        hk.stop()
        api.shutdown()
        engine.stop()
        app.quit()

    bridge.quit_req.connect(quit_app)

    tray = Tray(engine, ctrl, bar, studio, label, quit_app)
    if not hk.wait_ready():
        tray.tray.showMessage("Halo", f"Hotkey {label} is used by another app. Change it in Settings.",
                              QSystemTrayIcon.Warning, 6000)
    elif not show_window:
        tray.tray.showMessage("Halo is running", f"Press {label} to search, or click the tray icon to open Halo.",
                              QSystemTrayIcon.Information, 3500)
    if show_window:
        studio.show_window()
    app._halo_keep = (tray, bar, bridge, hk, api, studio)       # keep references alive
    return app.exec()
