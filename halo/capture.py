"""Wrapper for halo_capture.dll (DXGI duplication + GPU downscale)."""
import ctypes
import logging
import pathlib
import threading
import time

import numpy as np

log = logging.getLogger("halo.capture")
_DLL_PATH = pathlib.Path(__file__).with_name("halo_capture.dll")


def list_monitors():
    """Monitors as Windows sees them: device name (what DXGI needs) + friendly monitor name."""
    import win32api
    out = []
    for h, _, _ in win32api.EnumDisplayMonitors():
        mi = win32api.GetMonitorInfo(h)
        dev = mi["Device"]
        try:
            friendly = win32api.EnumDisplayDevices(dev, 0).DeviceString or dev
        except Exception:
            friendly = dev
        left, top, right, bottom = mi["Monitor"]
        out.append({"device": dev, "name": friendly, "width": right - left, "height": bottom - top,
                    "primary": bool(mi["Flags"] & 1)})
    return out


def resolve_monitor(monitor, monitor_name=None):
    """-> (DXGI device name or None for primary, description). Survives DISPLAYn renumbering."""
    if not monitor or monitor == "primary":
        return None, "primary monitor"
    try:
        mons = list_monitors()
    except Exception:
        return str(monitor), str(monitor)
    for m in mons:
        if m["device"].lower() == str(monitor).lower():
            return m["device"], m["name"]
    for key in (monitor_name, monitor):                    # by monitor name (e.g. 'AW2726DL')
        k = str(key or "").lower()
        if len(k) >= 3:
            for m in mons:
                if k in m["name"].lower() or m["name"].lower() in k:
                    return m["device"], m["name"]
    return None, "primary monitor (the selected one was not found)"


class Capture:
    """Calls on_frame(rgb_view) from a background thread, at most `fps` times per second.

    rgb_view is a (h, w, 3) uint8 view into a reused buffer: copy/convert it immediately.
    """

    def __init__(self, on_frame, monitor="primary", fps=60, target_w=128, monitor_name=None):
        self.on_frame = on_frame
        self.monitor = monitor
        self.monitor_name = monitor_name
        self.note = ""
        self.fps = fps
        self.target_w = target_w
        d = self._dll = ctypes.CDLL(str(_DLL_PATH))
        d.hc_error.restype = ctypes.c_char_p
        d.hc_adapter.restype = ctypes.c_char_p
        d.hc_output.restype = ctypes.c_wchar_p
        d.hc_init.argtypes = [ctypes.c_wchar_p, ctypes.c_int] + [ctypes.POINTER(ctypes.c_int)] * 4
        d.hc_grab.argtypes = [ctypes.c_int, ctypes.c_void_p]
        self._thread = None
        self._stop = threading.Event()
        self.size = None
        self.adapter = ""
        self.output = ""
        self.error = ""
        self.frames = 0

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="halo-capture", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None

    def _init(self):
        w, h, fw, fh = (ctypes.c_int() for _ in range(4))
        name, desc = resolve_monitor(self.monitor, self.monitor_name)
        self.note = "" if (name or self.monitor in (None, "", "primary")) else f"Using the {desc}"
        r = self._dll.hc_init(name, self.target_w, ctypes.byref(w), ctypes.byref(h), ctypes.byref(fw), ctypes.byref(fh))
        if r == -2 and name is not None:                   # monitor vanished: fall back to primary
            log.warning("monitor %s not found, falling back to the primary monitor", name)
            self.note = "Selected monitor not found - using the primary monitor"
            r = self._dll.hc_init(None, self.target_w, ctypes.byref(w), ctypes.byref(h), ctypes.byref(fw), ctypes.byref(fh))
        if r != 0:
            err = self._dll.hc_error().decode(errors="replace")
            if err != self.error:
                log.warning("capture init failed: %s", err)
            self.error = err
            return False
        self.size = (w.value, h.value)
        self.adapter = self._dll.hc_adapter().decode(errors="replace")
        self.output = self._dll.hc_output()
        self.error = ""
        self._buf = (ctypes.c_ubyte * (w.value * h.value * 4))()
        self._rgb = np.frombuffer(self._buf, np.uint8).reshape(h.value, w.value, 4)[..., 2::-1]
        log.info("capture %s on %s, %dx%d -> %dx%d, linear=%d",
                 self.output, self.adapter, fw.value, fh.value, w.value, h.value, self._dll.hc_linear())
        return True

    def _run(self):
        ok, backoff = False, 0.5
        min_dt = 1.0 / max(1, self.fps)
        while not self._stop.is_set():
            if not ok:
                ok = self._init()
                if not ok:
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, 3.0)
                    continue
                backoff = 0.5
            t0 = time.perf_counter()
            r = self._dll.hc_grab(100, self._buf)
            if r == 1:
                self.frames += 1
                try:
                    self.on_frame(self._rgb)
                except Exception:
                    log.exception("frame handler failed")
                rest = min_dt - (time.perf_counter() - t0)
                if rest > 0:
                    self._stop.wait(rest)
            elif r < 0:
                self.error = self._dll.hc_error().decode(errors="replace")
                log.info("capture lost (%s), re-initialising", self.error)
                ok = False
                self._dll.hc_close()
                self._stop.wait(0.3)
        self._dll.hc_close()
