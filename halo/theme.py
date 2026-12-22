"""Themes: colour tokens -> stylesheet + background painter settings."""
import ctypes
import winreg

from .icons import png_path

BASE = {
    "halo": dict(name="Halo Dark", dark=True, painter="blobs", bg="#0a0a12", side=(14, 14, 24, 215),
                 surface=(22, 22, 36, 200), surface_hi=(34, 34, 52, 225), input=(16, 16, 28, 230),
                 border=(70, 70, 104, 120), border_hi=(120, 110, 200, 170), text="#ececf6", muted="#9a9ab4",
                 accent="#8b7bff", accent_hi="#a597ff", accent_text="#ffffff",
                 blobs=["#6d5dfc", "#00c2ff", "#ff4fa3", "#2de2a6"]),
    "mono": dict(name="Mono", dark=True, painter="flat", bg="#000000", side=(6, 6, 6, 255),
                 surface=(14, 14, 14, 255), surface_hi=(26, 26, 26, 255), input=(10, 10, 10, 255),
                 border=(52, 52, 52, 255), border_hi=(140, 140, 140, 255), text="#f5f5f5", muted="#8c8c8c",
                 accent="#f5f5f5", accent_hi="#ffffff", accent_text="#000000", blobs=[]),
    "neon": dict(name="Cinematic / Gaming", dark=True, painter="neon", bg="#05050a", side=(9, 8, 18, 230),
                 surface=(14, 12, 26, 205), surface_hi=(26, 20, 46, 230), input=(10, 9, 20, 235),
                 border=(110, 60, 190, 120), border_hi=(0, 229, 255, 170), text="#f2f0ff", muted="#9a96bd",
                 accent="#b14cff", accent_hi="#c97bff", accent_text="#ffffff",
                 blobs=["#b14cff", "#00e5ff"]),
}
ORDER = ("halo", "mono", "neon", "windows")


def _windows_tokens():
    dark, accent = True, "#0078d4"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            dark = winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
            v = winreg.QueryValueEx(k, "AccentColor")[0]          # ABGR
            accent = "#%02x%02x%02x" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
    except OSError:
        pass
    if dark:
        return dict(name="Windows", dark=True, painter="mica", bg="#202020", side=(32, 32, 32, 150),
                    surface=(44, 44, 44, 170), surface_hi=(58, 58, 58, 200), input=(30, 30, 30, 200),
                    border=(255, 255, 255, 26), border_hi=(255, 255, 255, 60), text="#ffffff", muted="#a6a6a6",
                    accent=accent, accent_hi=_mix(accent, "#ffffff", 0.2), accent_text="#ffffff", blobs=[])
    return dict(name="Windows", dark=False, painter="mica", bg="#f3f3f3", side=(243, 243, 243, 150),
                surface=(255, 255, 255, 185), surface_hi=(251, 251, 251, 230), input=(255, 255, 255, 220),
                border=(0, 0, 0, 22), border_hi=(0, 0, 0, 60), text="#1b1b1b", muted="#5e5e5e",
                accent=accent, accent_hi=_mix(accent, "#000000", 0.12), accent_text="#ffffff", blobs=[])


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, k):
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * k) for x, y in zip(ra, rb))


def rgba(c, a=None):
    if isinstance(c, tuple):
        r, g, b = c[:3]
        a = c[3] if a is None and len(c) > 3 else (255 if a is None else a)
    else:
        r, g, b = _rgb(c)
        a = 255 if a is None else a
    return f"rgba({r},{g},{b},{int(a)})"


def tokens(name, tint=None):
    t = dict(_windows_tokens() if name == "windows" else BASE.get(name, BASE["halo"]))
    t["id"] = name if name in ORDER else "halo"
    if tint:                                               # accent follows the strip colour
        t["accent"] = _mix(t["accent"], tint, 0.65)
        t["accent_hi"] = _mix(t["accent"], "#ffffff", 0.2)
        if t["id"] == "mono":
            t["accent_text"] = "#000000"
    return t


def stylesheet(t):
    dark = t["dark"]
    ink = (255, 255, 255) if dark else (0, 0, 0)
    hover = rgba(ink, 16 if dark else 12)
    pressed = rgba(ink, 6 if dark else 20)
    chev = png_path("chevron-down", t["muted"])
    check = png_path("check", t["accent_text"], 14, 3.0)
    return f"""
QWidget {{ color: {t['text']}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 13px; }}
QMainWindow, QWidget#root {{ background: transparent; }}
QStackedWidget, QScrollArea, QWidget#page, QWidget#qt_scrollarea_viewport {{ background: transparent; border: none; }}
QWidget#side {{ background: {rgba(t['side'])}; border-right: 1px solid {rgba(t['border'])}; }}
QListWidget#nav {{ background: transparent; border: none; font-size: 14px; outline: 0; }}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: 10px; margin: 2px 10px; color: {t['muted']}; }}
QListWidget#nav::item:hover {{ background: {hover}; color: {t['text']}; }}
QListWidget#nav::item:selected {{ background: {rgba(t['accent'], 55)}; color: {t['text']}; border: 1px solid {rgba(t['accent'], 150)}; }}
QLabel#h1 {{ font-size: 24px; font-weight: 700; }}
QLabel#h2 {{ font-size: 15px; font-weight: 600; }}
QLabel#h3 {{ font-size: 14px; font-weight: 600; }}
QLabel#muted {{ color: {t['muted']}; }}
QLabel#error {{ color: #ff6b81; }}
QLabel#brand {{ font-size: 10px; letter-spacing: 4px; color: {t['muted']}; font-weight: 700; }}
QLabel#brand2 {{ font-size: 19px; font-weight: 700; }}
QFrame#card {{ background: {rgba(t['surface'])}; border: 1px solid {rgba(t['border'])}; border-radius: 16px; }}
QPushButton {{ background: {rgba(t['surface_hi'])}; border: 1px solid {rgba(t['border'])}; border-radius: 10px;
               padding: 8px 14px; color: {t['text']}; }}
QPushButton:hover {{ border-color: {rgba(t['border_hi'])}; }}
QPushButton:pressed {{ background: {pressed}; padding-top: 9px; padding-bottom: 7px; }}
QPushButton:checked {{ background: {t['accent']}; border: 1px solid {t['accent_hi']}; color: {t['accent_text']}; font-weight: 600; }}
QPushButton:checked:hover {{ background: {t['accent_hi']}; }}
QPushButton:disabled {{ color: {t['muted']}; background: {rgba(t['surface'])}; }}
QPushButton#primary {{ background: {t['accent']}; border-color: {t['accent_hi']}; color: {t['accent_text']}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {t['accent_hi']}; }}
QPushButton#primary:disabled {{ background: {rgba(t['accent'], 110)}; }}
QPushButton#power {{ font-size: 16px; font-weight: 700; padding: 14px 22px; border-radius: 14px; }}
QPushButton#tile {{ text-align: left; padding: 12px 14px; border-radius: 12px; font-size: 13px; }}
QPushButton#chip {{ padding: 6px 12px; border-radius: 15px; }}
QPushButton#flat {{ background: transparent; border: none; padding: 4px; }}
QLineEdit, QComboBox {{ background: {rgba(t['input'])}; border: 1px solid {rgba(t['border'])}; border-radius: 10px;
                        padding: 7px 10px; selection-background-color: {t['accent']}; selection-color: {t['accent_text']}; }}
QLineEdit:focus, QComboBox:focus, QComboBox:on {{ border-color: {t['accent']}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url({chev}); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{ background: {t['bg']}; border: 1px solid {rgba(t['border_hi'])}; padding: 4px; outline: 0;
                               selection-background-color: {t['accent']}; selection-color: {t['accent_text']}; }}
QSlider {{ min-height: 22px; }}
QSlider::groove:horizontal {{ height: 6px; background: {rgba(ink, 30)}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {t['bg']}; border: 3px solid {t['accent']}; width: 12px; height: 12px;
                               margin: -6px 0; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ border-color: {t['accent_hi']}; background: {t['accent_hi']}; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 1px solid {rgba(t['border_hi'])};
                        background: {rgba(t['input'])}; }}
QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
QCheckBox::indicator:checked {{ background: {t['accent']}; border-color: {t['accent_hi']}; image: url({check}); }}
QListWidget#grid {{ background: transparent; border: none; outline: 0; }}
QListWidget#grid::item {{ border-radius: 12px; padding: 4px; color: {t['text']}; }}
QListWidget#grid::item:hover {{ background: {hover}; }}
QListWidget#grid::item:selected {{ background: {rgba(t['accent'], 60)}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {rgba(ink, 45)}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {rgba(ink, 80)}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QMenu {{ background: {t['bg']}; border: 1px solid {rgba(t['border_hi'])}; padding: 6px; }}
QMenu::item {{ padding: 6px 20px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['accent']}; color: {t['accent_text']}; }}
QToolTip {{ background: {t['bg']}; color: {t['text']}; border: 1px solid {rgba(t['border_hi'])}; padding: 5px; }}
"""


def apply_window_effects(widget, t, mica=False):
    """Dark/light title bar for every theme; optional Mica backdrop for the Windows theme (Win 11)."""
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1 if t["dark"] else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), 4)          # DWMWA_USE_IMMERSIVE_DARK_MODE
        use_mica = mica and t["painter"] == "mica"
        kind = ctypes.c_int(2 if use_mica else 1)                            # DWMSBT_MAINWINDOW (Mica) / none
        ok = dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(kind), 4) == 0  # DWMWA_SYSTEMBACKDROP_TYPE

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

        m = MARGINS(-1, -1, -1, -1) if use_mica else MARGINS(0, 0, 0, 0)
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
        return ok
    except Exception:
        return False
