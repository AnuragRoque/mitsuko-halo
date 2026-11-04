"""Built-in scenes + user/AI scenes saved in %APPDATA%\\Halo\\scenes.json."""
import colorsys
import json
import random

from .config import USER_SCENES_PATH
from .effects import MOTIONS, normalize_scene

# type: dynamic (palette+motion) | screen (sync to monitor) | music (audio reactive)
BUILTIN = {
    "screen": {"type": "screen", "tags": ["sync", "ambilight", "screen sync", "match screen", "monitor"]},
    "movie": {"type": "screen", "look": {"smoothing": "soft", "saturation": 1.1},
              "tags": ["film", "cinema", "netflix", "youtube", "video", "watch", "series"]},
    "gaming": {"type": "screen", "look": {"smoothing": "instant", "saturation": 1.3},
               "tags": ["game", "play", "valorant", "cod", "fps", "gamer"]},
    "music": {"type": "music", "style": "spectrum", "tags": ["song", "spotify", "beat", "audio", "music sync", "songs"]},
    "music pulse": {"type": "music", "style": "pulse", "tags": ["bass", "dance", "club", "edm"]},
    "warm": {"palette": ["#ffb46b"], "motion": "static", "brightness": 0.75,
             "tags": ["warm light", "warm lights", "warm white", "2700k", "yellow light"]},
    "cool white": {"palette": ["#e8f0ff"], "motion": "static", "brightness": 0.8, "tags": ["white", "cool", "bright white"]},
    "study": {"palette": ["#fff1e0"], "motion": "static", "brightness": 0.9,
              "tags": ["focus", "reading", "read", "exam", "homework", "padhai", "concentrate"]},
    "work": {"palette": ["#f2f4ff", "#e6ecff"], "motion": "static", "brightness": 0.8,
             "tags": ["office", "productive", "meeting", "work mode"]},
    "coding": {"palette": ["#120a3a", "#2a1b6e", "#3b2f9e", "#0c5c78"], "motion": "drift", "speed": 0.15,
               "intensity": 0.35, "brightness": 0.55, "tags": ["code", "programming", "dev", "hacker", "developer"]},
    "relax": {"palette": ["#ff9a5a", "#ff7a59", "#c45a8a"], "motion": "breathe", "speed": 0.12, "intensity": 0.35,
              "brightness": 0.55, "tags": ["chill", "calm", "cozy", "lofi", "unwind", "rest"]},
    "forest": {"palette": ["#06290f", "#0f4d1f", "#2e7d32", "#66bb46", "#a5d66b"], "motion": "drift", "speed": 0.3,
               "intensity": 0.55, "brightness": 0.75, "accent": "#d8f5a2",
               "tags": ["nature", "jungle", "green", "trees", "woods", "forest dynamic"]},
    "wind": {"palette": ["#16324f", "#2c5d7c", "#5f9fb8", "#9fd3df"], "motion": "wind", "speed": 0.55,
             "intensity": 0.8, "brightness": 0.7, "accent": "#e6fbff",
             "tags": ["breeze", "air", "windy", "blowing", "wind blowing", "hawa"]},
    "moonlight": {"palette": ["#050d24", "#0d1d45", "#203a74", "#4a6fb0"], "motion": "twinkle", "speed": 0.25,
                  "intensity": 0.5, "brightness": 0.45, "accent": "#dbe7ff",
                  "tags": ["moon", "night sky", "stars", "starry", "midnight", "chand"]},
    "ocean": {"palette": ["#011f3f", "#03396c", "#005b96", "#2a9df4", "#7fd7ff"], "motion": "ocean", "speed": 0.35,
              "intensity": 0.6, "brightness": 0.7, "tags": ["sea", "waves", "water", "beach", "underwater"]},
    "sunset": {"palette": ["#2b1055", "#7b2a7d", "#d7385e", "#f27a3d", "#ffb347"], "motion": "drift", "speed": 0.15,
               "intensity": 0.4, "brightness": 0.7, "tags": ["golden hour", "dusk", "evening", "sunrise"]},
    "aurora": {"palette": ["#003b2f", "#00a37a", "#3ef0a8", "#5b3fd6", "#a35bff"], "motion": "aurora", "speed": 0.4,
               "intensity": 0.7, "brightness": 0.75, "tags": ["northern lights", "borealis"]},
    "fire": {"palette": ["#1a0000", "#7a0f00", "#d63a00", "#ff7b00", "#ffc24d"], "motion": "fire", "speed": 0.55,
             "intensity": 0.8, "brightness": 0.85, "tags": ["flame", "fireplace", "campfire", "aag"]},
    "candle": {"palette": ["#ff7a1a", "#ff9b3d", "#ffb870"], "motion": "candle", "speed": 0.5, "intensity": 0.6,
               "brightness": 0.5, "tags": ["candlelight", "romantic", "dinner", "diya"]},
    "rainbow": {"palette": ["#ff0000"], "motion": "rainbow", "speed": 0.3, "brightness": 0.8,
                "tags": ["rgb", "colorful", "colourful", "unicorn"]},
    "party": {"palette": ["#ff0000"], "motion": "rainbow", "speed": 1.0, "brightness": 1.0,
              "tags": ["disco", "celebrate", "fun", "birthday"]},
    "cyberpunk": {"palette": ["#ff00a0", "#7a00ff", "#00e5ff"], "motion": "wave", "speed": 0.2, "brightness": 0.8,
                  "tags": ["neon", "synthwave", "vaporwave", "retro"]},
    "night": {"palette": ["#3a0a00", "#5a1a05"], "motion": "static", "brightness": 0.18,
              "tags": ["sleep", "bedtime", "night light", "sona"]},
}


def load_user():
    try:
        data = json.loads(USER_SCENES_PATH.read_text(encoding="utf-8"))
        return {k.lower(): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        return {}


def load_all():
    out = {}
    for name, sc in BUILTIN.items():
        out[name] = dict(sc, name=name, builtin=True)
    for name, sc in load_user().items():
        out[name] = dict(sc, name=name, builtin=False)
    return out


def save_user(name, scene):
    name = name.lower().strip()[:40]
    data = load_user()
    clean = {k: v for k, v in scene.items() if k not in ("builtin",)}
    clean["name"] = name
    data[name] = clean
    USER_SCENES_PATH.parent.mkdir(parents=True, exist_ok=True)
    USER_SCENES_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return name


def surprise():
    """A fresh random-but-harmonious dynamic scene."""
    h = random.random()
    scheme = random.choice(["analogous", "complement", "triad"])
    offs = {"analogous": [0, 0.06, 0.12, 0.18], "complement": [0, 0.04, 0.5, 0.54], "triad": [0, 0.33, 0.66]}[scheme]
    pal = []
    for k, o in enumerate(offs):
        s = random.uniform(0.65, 1.0)
        v = random.uniform(0.45, 1.0) if k else random.uniform(0.25, 0.6)
        r, g, b = colorsys.hsv_to_rgb((h + o) % 1.0, s, v)
        pal.append("#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255)))
    motion = random.choice([m for m in MOTIONS if m not in ("static", "rainbow", "candle", "fire")])
    return normalize_scene({"name": "surprise", "palette": pal, "motion": motion,
                            "speed": random.uniform(0.15, 0.6), "intensity": random.uniform(0.4, 0.8),
                            "brightness": random.uniform(0.55, 0.85)})
