"""System-wide hotkey via Win32 RegisterHotKey (no keyboard hooks)."""
import ctypes
import logging
import threading
from ctypes import wintypes

log = logging.getLogger("halo.hotkey")

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse_combo(combo):
    mods, vk = 0, None
    for part in combo.lower().replace(" ", "").split("+"):
        if part in MODS:
            mods |= MODS[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part == "space":
            vk = 0x20
        elif part.startswith("f") and part[1:].isdigit():
            vk = 0x6F + int(part[1:])
    return mods, vk


class HotkeyThread(threading.Thread):
    def __init__(self, combo, callback):
        super().__init__(name="halo-hotkey", daemon=True)
        self.combo = combo
        self.callback = callback
        self.ok = None
        self._tid = None
        self._ready = threading.Event()

    def run(self):
        self._tid = _kernel32.GetCurrentThreadId()
        mods, vk = parse_combo(self.combo)
        self.ok = bool(vk) and bool(_user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk))
        self._ready.set()
        if not self.ok:
            log.warning("could not register hotkey %s (in use by another app?)", self.combo)
            return
        log.info("hotkey %s registered", self.combo)
        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.callback()
                except Exception:
                    log.exception("hotkey callback failed")
        _user32.UnregisterHotKey(None, 1)

    def wait_ready(self, timeout=2.0):
        self._ready.wait(timeout)
        return bool(self.ok)

    def stop(self):
        if self._tid:
            _user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
