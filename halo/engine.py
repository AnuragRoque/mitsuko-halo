"""The render loop: mode -> smart smoothing -> look (brightness/warmth/gamma) -> strip.

Everything that changes the lights goes through Engine.apply(actions) with plain dicts,
so the tray menu, the search bar, the local API and the AI all speak the same language.
"""
import logging
import random
import threading
import time

import numpy as np

from . import scenes as scenelib
from .colorutil import warmth_gains
from .device import LedDevice
from .effects import MOTIONS, SceneMode, normalize_scene
from .lamp import ZONES as LAMP_ZONES, BleLamp
from .layout import Layout
from .music import MUSIC_STYLES, AudioAnalyzer, MusicMode
from .screen import ScreenMode

log = logging.getLogger("halo.engine")

SCENE_TWEAKS = ("speed", "tail", "intensity", "background", "count", "direction", "overlay", "palette",
                "accent", "rotate")

# (slow tau, fast tau) in seconds: small changes glide, big changes (scene cuts) snap.
SMOOTHING = {"soft": (0.35, 0.09), "normal": (0.16, 0.05), "instant": (0.06, 0.02)}


def _clamp(v, lo, hi):
    return max(lo, min(hi, float(v)))


class Engine:
    def __init__(self, cfg):
        self.cfg = cfg
        d = cfg["device"]
        self.device = LedDevice(n=80, port=d["port"], baud=d["baud"])
        segs = cfg["layout"]["segments"]
        if segs == [["left", 13], ["top", 26], ["right", 13], ["bottom", 28]]:      # old, slightly wrong map
            segs = cfg["layout"]["segments"] = [["left", 14], ["top", 26], ["right", 14], ["bottom", 26]]
        if cfg["layout"].get("auto", True) and self.device.connect():
            detected = self.device.layout_segments()
            if detected:
                if detected != segs:
                    log.info("LED layout from the strip: %s (was %s)", detected, segs)
                segs = cfg["layout"]["segments"] = detected
        self.layout = Layout(segs)
        self.device.set_count(self.layout.n)
        self.lamp = BleLamp(cfg["lamp"], on_change=cfg.save_soon)   # optional Bluetooth room lamp
        n = self.layout.n
        self.fps = int(d["fps"])
        self.cur = np.zeros((n, 3), np.float32)
        self.out = np.zeros((n, 3), np.uint8)
        self.scenes = scenelib.load_all()
        self.analyzer = AudioAnalyzer()
        self.screen = ScreenMode(self.layout, cfg, self.analyzer)
        self.perf = False
        self._perf_prev = None
        self.auto = None
        self.mode = None
        self.mode_name = None
        self.scene_name = None
        self.scene_def = None
        self._sleeping = False
        self._transition_until = 0.0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._gains_key = None
        self._gains = np.ones(3, np.float32)
        self.stats = {"fps": 0.0}

    # ------------------------------------------------------------------ properties
    @property
    def look(self):
        return self.cfg["look"]

    @property
    def state(self):
        return self.cfg["state"]

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        st = self.state
        self.analyzer.range_db = 54.0 - 24.0 * float(self.cfg["music"]["sensitivity"])
        try:
            key = scenelib.find(self.scenes, st["scene"]) if st.get("scene") else None
            if key and st.get("mode") in ("scene", "custom", "music", "screen"):
                self.activate_scene(key, save=False)
            elif st.get("mode") == "music":
                self.activate_music(st.get("music_style", "spectrum"), save=False)
            elif st.get("mode") == "custom" and isinstance(st.get("scene_def"), dict):
                self.activate_scene_def(st["scene_def"], save=False)
            else:
                self.activate_screen(save=False)
        except Exception:
            log.exception("restore failed; falling back to screen sync")
            self.activate_screen(save=False)
        if self.cfg["performance"].get("enabled"):
            self.cfg["performance"]["enabled"] = False
            self.set_performance(True)
        from .automode import AutoMode
        self.auto = AutoMode(self)
        self.auto.start()
        self._thread = threading.Thread(target=self._run, name="halo-render", daemon=True)
        self._thread.start()
        if self.cfg["lamp"].get("enabled"):
            self.lamp.start()

    def stop(self):
        if self.auto:
            self.auto.stop()
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        with self._lock:
            if self.mode:
                self.mode.deactivate()
        self.device.close(blank=True)
        self.lamp.stop(off=True)

    # ------------------------------------------------------------------ modes
    def _switch(self, mode, mode_name, scene_name=None, scene_def=None, save=True):
        with self._lock:
            old = self.mode
            if old is not None and old is not mode:
                old.deactivate()
            if self.state["power"]:
                mode.activate()
                self._sleeping = False
            else:
                self._sleeping = True
            self.mode, self.mode_name, self.scene_name, self.scene_def = mode, mode_name, scene_name, scene_def
            self._transition_until = time.perf_counter() + 0.8
            self.state["mode"] = mode_name
            self.state["scene"] = scene_name
            self.state["scene_def"] = scene_def if mode_name == "custom" else None
        if save:
            self.cfg.save_soon()

    def activate_screen(self, scene_name=None, save=True):
        self._switch(self.screen, "screen", scene_name, save=save)

    def activate_music(self, style="spectrum", palette=None, breathe=False, scene_name=None, save=True):
        style = style if style in MUSIC_STYLES else "spectrum"
        self.state["music_style"] = style
        self._switch(MusicMode(self.layout, self.analyzer, style, palette, breathe), "music", scene_name or "music", save=save)

    def activate_scene(self, key, save=True):
        sc = self.scenes[key]
        kind = sc.get("type", "dynamic")
        if kind == "screen":
            for k, v in (sc.get("look") or {}).items():
                self.look[k] = v
            if sc.get("movie"):
                self.look["screen_style"] = self.cfg["capture"].get("movie_style", "ambient")
            self.activate_screen(scene_name=key if key != "screen" else None, save=save)
        elif kind == "music":
            self.activate_music(sc.get("style", "spectrum"), sc.get("palette"), sc.get("breathe", False),
                                scene_name=key, save=save)
        else:
            self._switch(SceneMode(sc, self.layout), "scene", key, save=save)

    def activate_scene_def(self, sd, save=True):
        sd = normalize_scene(sd)
        self._switch(SceneMode(sd, self.layout), "custom", None, scene_def=sd, save=save)

    def reload_scenes(self):
        with self._lock:
            self.scenes = scenelib.load_all()

    def title_of(self, key):
        sc = self.scenes.get(key) if key else None
        return sc.get("title", key) if sc else (key or "")

    PERF_SCENES = ("warm", "natural white", "cool white", "study", "work", "coding", "relax", "night")

    def set_performance(self, on, scene=None):
        """Low-power mode: a static light at full brightness; no capture, no audio, idle render loop."""
        with self._lock:
            p = self.cfg["performance"]
            if scene and scene in self.scenes:
                p["scene"] = scene
            if on:
                if not self.perf:
                    self._perf_prev = (self.mode_name, self.scene_name, self.scene_def, self.look["brightness"])
                    self.look["brightness"] = 1.0
                key = p.get("scene") if p.get("scene") in self.scenes else "warm"
                sc = dict(self.scenes[key], motion="static", overlay="none")      # always the still version
                self._switch(SceneMode(sc, self.layout), "scene", key, save=False)
                self.perf = True
                p["enabled"] = True
            elif self.perf:
                self.perf = False
                p["enabled"] = False
                mode, key, sd, bright = self._perf_prev or ("screen", None, None, self.look["brightness"])
                self.look["brightness"] = bright
                if key and key in self.scenes:
                    self.activate_scene(key)
                elif mode == "custom" and sd:
                    self.activate_scene_def(sd)
                elif mode == "music":
                    self.activate_music(self.state.get("music_style", "spectrum"))
                else:
                    self.activate_screen()
        log.info("performance mode %s (%s)", "on" if self.perf else "off", self.cfg["performance"].get("scene"))
        self.cfg.save_soon()

    def corner_test(self, seconds=20):
        """Light the LED on each side of every corner (red = end of a side, green = start of the next)."""
        with self._lock:
            prev = (self.mode_name, self.scene_name, self.scene_def)
            n, leds, start = self.layout.n, ["#000000"] * self.layout.n, 0
            for _, count in self.layout.segments:
                leds[start % n] = "#00ff00"
                leds[(start - 1) % n] = "#ff0000"
                start += count
            self.activate_scene_def({"title": "Corner check", "motion": "paint", "leds": leds}, save=False)

        def restore():
            mode, key, sd = prev
            with self._lock:
                if key and key in self.scenes:
                    self.activate_scene(key, save=False)
                elif mode == "custom" and sd:
                    self.activate_scene_def(sd, save=False)
                elif mode == "music":
                    self.activate_music(self.state.get("music_style", "spectrum"), save=False)
                else:
                    self.activate_screen(save=False)

        t = threading.Timer(seconds, restore)
        t.daemon = True
        t.start()

    def set_capture_monitor(self, monitor, name=None):
        self.cfg["capture"]["monitor"] = monitor or "primary"
        self.cfg["capture"]["monitor_name"] = name
        with self._lock:
            cap = self.screen.capture
            if cap is not None:
                running = cap.running
                cap.stop()
                cap.monitor, cap.monitor_name = self.cfg["capture"]["monitor"], name
                if running:
                    cap.start()
        log.info("capture monitor -> %s (%s)", monitor, name)
        self.cfg.save_soon()

    def current_scene_dict(self):
        if isinstance(self.mode, SceneMode):
            return dict(self.mode.scene)
        return None

    def set_power(self, on):
        with self._lock:
            self.state["power"] = bool(on)
            if on and self._sleeping and self.mode is not None:
                self.mode.activate()
                self._sleeping = False
            self._transition_until = time.perf_counter() + 0.8

    # ------------------------------------------------------------------ actions
    def apply(self, actions):
        """Apply a list of action dicts. Returns a short human label."""
        labels = []
        with self._lock:
            for a in actions or []:
                if not isinstance(a, dict):
                    continue
                visual = False
                if "performance" in a or "performance_scene" in a:
                    self.set_performance(bool(a.get("performance", True)), a.get("performance_scene"))
                    labels.append("Performance mode " + ("on" if self.perf else "off"))
                    continue
                if a.get("movie_style") in ("ambient", "action"):
                    self.cfg["capture"]["movie_style"] = a["movie_style"]
                    if self.scene_name == "movie":
                        self.look["screen_style"] = a["movie_style"]
                    labels.append(f"Movie feel: {a['movie_style']}")
                if a.get("screen_style") in ("ambient", "action"):
                    self.look["screen_style"] = a["screen_style"]
                    labels.append(f"Screen feel: {a['screen_style']}")
                if "flash" in a:
                    self.look["flash"] = _clamp(a["flash"], 0, 1)
                if "music_react" in a:
                    self.look["music_react"] = bool(a["music_react"])
                if self.perf and any(k in a for k in ("scene", "scene_def", "random", "mode", "motion")):
                    self.perf = False                       # picking something else leaves performance mode
                    self.cfg["performance"]["enabled"] = False
                if a.get("toggle_power"):
                    self.set_power(not self.state["power"])
                    labels.append("On" if self.state["power"] else "Off")
                if "power" in a:
                    self.set_power(bool(a["power"]))
                    labels.append("On" if a["power"] else "Off")
                if a.get("random"):
                    sd = scenelib.surprise()
                    self.activate_scene_def(sd)
                    labels.append(f"Surprise ({sd['motion']})")
                    visual = True
                if "scene" in a:
                    key = scenelib.find(self.scenes, a["scene"])
                    if key:
                        self.activate_scene(key)
                        labels.append(self.title_of(key))
                        visual = True
                if isinstance(a.get("scene_def"), dict):
                    sd = normalize_scene(a["scene_def"])
                    if a.get("save"):
                        key = scenelib.save_custom(sd, key=a.get("key"))
                        self.scenes = scenelib.load_all()
                        self.activate_scene(key, save=not a.get("preview"))
                        labels.append(f"Saved “{sd['title']}” to Custom")
                    else:
                        self.activate_scene_def(sd, save=not a.get("preview"))
                        labels.append(sd["title"])
                    visual = True
                if a.get("delete_scene"):
                    if scenelib.delete_custom(str(a["delete_scene"])):
                        self.scenes = scenelib.load_all()
                        labels.append("Deleted")
                if "mode" in a:
                    if a["mode"] == "screen":
                        self.activate_screen()
                        labels.append("Screen sync")
                        visual = True
                    elif a["mode"] == "music":
                        self.activate_music(a.get("style", self.state.get("music_style", "spectrum")), a.get("palette"))
                        labels.append("Music")
                        visual = True
                if "music_sensitivity" in a:
                    s = _clamp(a["music_sensitivity"], 0, 1)
                    self.cfg["music"]["sensitivity"] = s
                    self.analyzer.range_db = 54.0 - 24.0 * s
                    labels.append(f"Music sensitivity {round(s * 100)}%")
                if "motion" in a and a["motion"] in MOTIONS:
                    sd = self.current_scene_dict()
                    if sd:
                        sd["motion"] = a["motion"]
                        self.activate_scene_def(sd)
                        labels.append(a["motion"].title())
                for key, delta_key, lo, hi, fmt in (
                    ("brightness", "brightness_delta", 0.02, 1.0, lambda v: f"{round(v * 100)}%"),
                    ("saturation", "saturation_delta", 0.3, 2.0, lambda v: f"Saturation {v:.2f}"),
                    ("warmth", "warmth_delta", -1.0, 1.0, lambda v: f"Warmth {v:+.2f}"),
                ):
                    if key in a:
                        self.look[key] = _clamp(a[key], lo, hi)
                        labels.append(fmt(self.look[key]))
                    if delta_key in a:
                        self.look[key] = _clamp(self.look[key] + float(a[delta_key]), lo, hi)
                        labels.append(fmt(self.look[key]))
                if "lamp" in a:
                    on = bool(a["lamp"])
                    self.cfg["lamp"]["enabled"] = on
                    if on:
                        self.lamp.start()
                    else:                                   # disconnecting can take a second: not under the lock
                        threading.Thread(target=self.lamp.stop, kwargs={"off": True}, daemon=True).start()
                    labels.append("Room lamp " + ("on" if on else "off"))
                if a.get("lamp_zone") in LAMP_ZONES:
                    self.cfg["lamp"]["zone"] = a["lamp_zone"]
                    labels.append(f"Lamp follows {a['lamp_zone']}")
                if a.get("smoothing") in SMOOTHING:
                    self.look["smoothing"] = a["smoothing"]
                    labels.append(f"{a['smoothing'].title()} response")
                tweak = {k: a[k] for k in SCENE_TWEAKS if k in a}
                for k in ("speed", "tail", "intensity"):
                    if f"{k}_delta" in a:
                        tweak[k + "_delta"] = float(a[f"{k}_delta"])
                if tweak:
                    sd = self.current_scene_dict()
                    if sd:
                        for k, v in tweak.items():
                            if k.endswith("_delta"):
                                base = k[:-6]
                                sd[base] = _clamp(sd.get(base, 0.4) + v, 0, 1)
                            else:
                                sd[k] = v
                        self.activate_scene_def(sd)
                        labels.append("Tweaked " + ", ".join(k.replace("_delta", "") for k in tweak))
                if visual and not self.state["power"]:
                    self.set_power(True)
        self.cfg.save_soon()
        label = " · ".join(labels) if labels else "No change"
        if not any(isinstance(a, dict) and a.get("preview") for a in actions or []):
            log.info("apply %s -> %s", actions, label)
        return label

    # ------------------------------------------------------------------ status
    def snapshot(self):
        cap = self.screen.capture
        avg = self.out.mean(axis=0) if self.out is not None else np.zeros(3)
        return {
            "power": self.state["power"],
            "mode": self.mode_name,
            "scene": self.scene_name,
            "scene_title": self.title_of(self.scene_name) if self.scene_name else
            ((self.scene_def or {}).get("title") or {"screen": "Screen sync", "music": "Music"}.get(self.mode_name, "")),
            "brightness": self.look["brightness"],
            "smoothing": self.look["smoothing"],
            "saturation": self.look["saturation"],
            "warmth": self.look["warmth"],
            "device": self.device.status,
            "port": self.device.port,
            "fps": round(self.stats["fps"], 1),
            "capture": {"adapter": cap.adapter, "output": cap.output, "error": cap.error, "note": cap.note,
                        "running": cap.running} if cap else None,
            "layout": [list(s) for s in self.layout.segments],
            "music_alive": self.analyzer.alive,
            "performance": self.perf,
            "performance_scene": self.cfg["performance"].get("scene", "warm"),
            "auto": self.auto.active if self.auto else None,
            "auto_enabled": bool(self.cfg["auto"].get("enabled")),
            "screen_style": self.look.get("screen_style", "ambient"),
            "movie_style": self.cfg["capture"].get("movie_style", "ambient"),
            "music_react": bool(self.look.get("music_react")),
            "avg_rgb": [int(v) for v in avg],
            "lamp": {"enabled": bool(self.cfg["lamp"].get("enabled")), "status": self.lamp.status,
                     "note": self.lamp.note, "name": self.lamp.name, "zone": self.cfg["lamp"].get("zone", "all"),
                     "rgb": list(self.lamp.rgb)},
            "scenes": sorted(self.scenes),
        }

    # ------------------------------------------------------------------ render loop
    def _gains_now(self):
        key = (self.look["warmth"], tuple(self.look["white_balance"]))
        if key != self._gains_key:
            self._gains = warmth_gains(key[0]) * np.asarray(key[1], np.float32)
            self._gains_key = key
        return self._gains

    def _look_key(self):
        lk = self.look
        return (lk["brightness"], lk["gamma"], lk["warmth"], tuple(lk["white_balance"]))

    def _run(self):
        period = 1.0 / max(10, self.fps)
        next_t = last = time.perf_counter()
        sent, fps_t, last_send, last_out = 0, last, 0.0, None
        zero = np.zeros_like(self.cur)
        last_target, settled, last_look = None, False, None
        out = self.out
        while not self._stop.is_set():
            now = time.perf_counter()
            dt = min(0.1, now - last)
            last = now
            dirty = False
            with self._lock:
                mode, power = self.mode, self.state["power"]
                try:
                    target = mode.render(now, dt) if (power and mode is not None and not self._sleeping) else zero
                except Exception:
                    log.exception("render failed")
                    target = None
                if target is not None:
                    idle = target is last_target and settled and now >= self._transition_until
                    if not idle:
                        adaptive = bool(power and mode is not None and mode.smooth)
                        self._smooth(np.clip(target, 0, None), dt, now, adaptive)
                        settled = float(np.abs(target - self.cur).max()) < 1e-4
                        last_target = target
                        dirty = True
                if not power and not self._sleeping and self.cur.max() < 0.002 and mode is not None:
                    mode.deactivate()                     # faded out: stop capture/audio
                    self._sleeping = True
                    self.cur[:] = 0.0                     # finish on true black (gamma turns 0.001 into ~4/255)
                    dirty = True
                look = self._look_key()
            if dirty or look != last_look:
                out = self._encode()
                last_look = look
            changed = last_out is None or not np.array_equal(out, last_out)
            if changed or now - last_send > 5.0:              # the strip holds the last frame by itself
                if self.device.send(out):
                    sent += 1
                last_send, last_out = now, out
            self.out = out
            self.lamp.push(out, power, self.layout)
            if now - fps_t >= 1.0:
                self.stats["fps"] = sent / (now - fps_t)
                sent, fps_t = 0, now
            if not dirty and settled and (self.perf or (mode is not None and getattr(mode, "static", False))):
                self._stop.wait(0.25 if self.perf else 0.05)    # nothing is changing: idle
                next_t = time.perf_counter()
                continue
            next_t += period
            delay = next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.perf_counter()

    def _smooth(self, target, dt, now, adaptive):
        cur = self.cur
        if now < self._transition_until:
            tau = np.full(len(cur), 0.22, np.float32)               # crossfade between modes
        elif adaptive:
            slow, fast = SMOOTHING.get(self.look["smoothing"], SMOOTHING["normal"])
            d = np.abs(np.sqrt(target) - np.sqrt(cur)).max(axis=1)  # ~perceptual difference
            k = np.clip((d - 0.03) / 0.22, 0, 1)
            if d.mean() > 0.18:
                k[:] = 1.0                                          # scene cut: snap everything
            tau = slow + (fast - slow) * k
            if self.look.get("screen_style") == "action":           # brightening is instant, fading stays smooth
                up = target.max(axis=1) > cur.max(axis=1) + 0.002
                tau = np.where(up, 0.012, tau)
        else:
            tau = np.full(len(cur), 0.03, np.float32)
        a = (1.0 - np.exp(-dt / tau)).astype(np.float32)
        cur += (target - cur) * a[:, None]

    def _encode(self):
        lin = self.cur * float(self.look["brightness"]) * self._gains_now()
        enc = np.clip(lin, 0, 1) ** (1.0 / float(self.look["gamma"]))
        return (enc * 255 + 0.5).astype(np.uint8)
