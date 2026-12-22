"""Settings in %APPDATA%\\Halo\\config.json, merged over the defaults below."""
import copy
import json
import os
import pathlib
import threading

APP_DIR = pathlib.Path(os.environ.get("APPDATA", str(pathlib.Path.home()))) / "Halo"
CONFIG_PATH = APP_DIR / "config.json"
USER_SCENES_PATH = APP_DIR / "scenes.json"
LOG_PATH = APP_DIR / "halo.log"

DEFAULTS = {
    "device": {"port": "auto", "baud": 460800, "fps": 100},
    # Clockwise from the bottom of the left side. auto = read from the strip's info bytes
    # (AStrip 5: left 14, top 26, right 14, bottom 13+13); segments are the fallback.
    "layout": {"auto": True, "segments": [["left", 14], ["top", 26], ["right", 14], ["bottom", 26]]},
    "capture": {"monitor": "primary", "monitor_name": None, "fps": 60, "depth": 0.14, "letterbox": True,
                "aspect": "auto",           # auto | off | 16:9 | 21:9 | 4:3
                "movie_style": "ambient"},  # what the Movie scene uses: ambient | action
    "look": {
        "brightness": 0.85,
        "saturation": 1.15,
        "gamma": 2.2,
        "warmth": 0.0,
        "smoothing": "normal",          # soft | normal | instant
        "white_balance": [1.0, 1.0, 1.0],
        "screen_style": "ambient",      # ambient | action (instant flashes for blasts/gunfire)
        "flash": 0.8,                   # strength of action flashes
        "music_react": False,           # screen sync + beat reaction (music videos)
    },
    "state": {"power": True, "mode": "screen", "scene": None, "music_style": "spectrum"},
    "music": {"sensitivity": 0.5},
    # Switch screen sync to Movie / Gaming when something goes fullscreen on the captured monitor.
    "auto": {"enabled": True, "games": True,
             "video_apps": ["vlc.exe", "mpc-hc64.exe", "mpc-hc.exe", "mpc-be64.exe", "potplayermini64.exe",
                            "potplayer.exe", "mpv.exe", "wmplayer.exe", "video.ui.exe", "microsoft.media.player.exe",
                            "kodi.exe", "stremio.exe", "plex.exe", "webtorrent.exe", "netflix.exe", "wwahost.exe",
                            "smplayer.exe", "kmplayer.exe", "jellyfin.exe", "applicationframehost.exe"],
             "browsers": ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe",
                          "vivaldi.exe", "arc.exe", "zen.exe", "browseros.exe"],
             "ignore": ["explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
                        "lockapp.exe", "textinputhost.exe", "pythonw.exe", "python.exe", "code.exe",
                        "windowsterminal.exe", "snippingtool.exe", "screenclippinghost.exe", "taskmgr.exe",
                        "powerpnt.exe", "claude.exe"]},
    # Low-power static light: no capture, no audio, render loop idles.
    "performance": {"enabled": False, "scene": "warm"},
    # Bluetooth room lamp (LEDDMX) that follows the strip as one colour. zone: all | top | left | right | bottom
    "lamp": {"enabled": False, "zone": "all", "name_prefix": "LEDDMX", "address": None, "max_hz": 20},
    "ui": {"theme": "halo", "tint": False, "animate": True, "mica": False},
    "favourites": [],
    "hotkey": "ctrl+alt+l",
    "ai": {
        "provider": "claude_code",      # claude_code | openai | ollama | none
        "openai_api_key": "",
        "openai_model": "gpt-4o-mini",
        "claude_model": "haiku",
        "ollama_model": "qwen3.5:0.8b",
        "timeout": 90,
    },
    "close_ambit": True,
    "api_port": 47800,
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        self.data = _merge(DEFAULTS, data)
        self._lock = threading.Lock()
        self._timer = None
        if not CONFIG_PATH.exists():
            self.save()

    def __getitem__(self, key):
        return self.data[key]

    def save_soon(self, delay=1.0):
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(delay, self.save)
            self._timer.daemon = True
            self._timer.start()

    def save(self):
        with self._lock:
            tmp = CONFIG_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, CONFIG_PATH)
