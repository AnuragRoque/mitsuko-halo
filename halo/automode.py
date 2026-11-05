"""Auto Movie / Gaming: when something goes fullscreen on the captured monitor, switch screen sync to the
matching preset; restore the previous settings when it leaves fullscreen.

Only acts while the user is in plain screen sync (never overrides a scene or music the user picked).
Browsers and video players -> Movie; any other fullscreen app -> Gaming (if enabled).
"""
import logging
import threading

log = logging.getLogger("halo.auto")

LOOK_KEYS = ("smoothing", "saturation", "screen_style", "music_react")
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def foreground_fullscreen():
    """-> (exe name, monitor device) of a fullscreen foreground window, or (None, None)."""
    import psutil
    import win32api
    import win32con
    import win32gui
    import win32process
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or win32gui.GetClassName(hwnd) in SHELL_CLASSES:
        return None, None
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    mi = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST))
    ml, mt, mr, mb = mi["Monitor"]
    if not (l <= ml and t <= mt and r >= mr and b >= mb):
        return None, None
    try:
        exe = psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name().lower()
    except Exception:
        return None, None
    return exe, mi["Device"]


class AutoMode:
    def __init__(self, engine):
        self.engine = engine
        self.active = None            # "movie" | "gaming" | None
        self._prev = None
        self._candidate, self._count = None, 0
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="halo-auto", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _decide(self):
        cfg = self.engine.cfg["auto"]
        exe, device = foreground_fullscreen()
        if not exe:
            return None
        cap = self.engine.screen.capture
        if cap is not None and cap.output and device and device.lower() != cap.output.lower():
            return None                                     # fullscreen on the other monitor
        if exe in {x.lower() for x in cfg.get("ignore", [])}:
            return None
        if exe in {x.lower() for x in cfg.get("video_apps", [])} | {x.lower() for x in cfg.get("browsers", [])}:
            return "movie"
        return "gaming" if cfg.get("games", True) else None

    def _run(self):
        while not self._stop.wait(1.0):
            eng = self.engine
            try:
                if not eng.cfg["auto"].get("enabled") or eng.perf or not eng.state.get("power"):
                    decision = None
                else:
                    decision = self._decide()
            except Exception as e:
                log.debug("auto check failed: %s", e)
                decision = None
            if decision == self._candidate:                 # require 2 checks in a row (debounce)
                self._count += 1
            else:
                self._candidate, self._count = decision, 1
            if self._count >= 2:
                self._apply(decision)

    def _apply(self, decision):
        eng = self.engine
        with eng._lock:
            if self.active and (eng.mode_name != "screen" or eng.scene_name != self.active):
                self.active, self._prev = None, None        # the user changed things: stop managing
                return
            if decision == self.active:
                return
            if decision:
                if self.active is None:
                    if eng.mode_name != "screen" or eng.scene_name not in (None, "screen"):
                        return                              # only from plain screen sync
                    self._prev = (eng.scene_name, {k: eng.look.get(k) for k in LOOK_KEYS})
                eng.activate_scene(decision, save=False)
                self.active = decision
                log.info("auto -> %s", decision)
            elif self.active:
                prev_key, look = self._prev or (None, {})
                eng.activate_scene(prev_key or "screen", save=False)
                for k, v in look.items():
                    if v is not None:
                        eng.look[k] = v
                log.info("auto -> back to %s", prev_key or "screen")
                self.active, self._prev = None, None
