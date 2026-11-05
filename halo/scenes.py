"""Scene library.

  Scenes  = Halo built-ins (+ categories) and everything imported from Ambit (presets/ambit.json)
  Custom  = scenes you or the AI create: one JSON file each in %APPDATA%\\Halo\\custom\\

Every scene has a unique key ("forest", "ambit:forest", "card:forest", "custom:diwali", "music:pop"),
a display title, a category and a source (halo | ambit | custom).
"""
import colorsys
import json
import pathlib
import random
import re

from .config import APP_DIR, USER_SCENES_PATH
from .effects import MOTIONS, normalize_scene

PRESETS_PATH = pathlib.Path(__file__).with_name("presets") / "ambit.json"
CUSTOM_DIR = APP_DIR / "custom"

# type: dynamic (palette+motion) | screen (sync to monitor) | music (audio reactive)
BUILTIN = {
    # -- Sync
    "screen": {"type": "screen", "cat": "Sync", "look": {"screen_style": "ambient", "music_react": False},
               "tags": ["sync", "ambilight", "screen sync", "match screen", "monitor"]},
    "movie": {"type": "screen", "cat": "Sync", "movie": True, "look": {"smoothing": "soft", "saturation": 1.1, "music_react": False},
              "tags": ["film", "cinema", "netflix", "youtube", "video", "watch", "series"]},
    "action movie": {"type": "screen", "cat": "Sync", "look": {"smoothing": "normal", "saturation": 1.2,
                                                               "screen_style": "action", "music_react": False},
                     "tags": ["action", "explosions", "blast", "war", "marvel", "thriller", "action film"]},
    "gaming": {"type": "screen", "cat": "Sync", "look": {"smoothing": "instant", "saturation": 1.3,
                                                         "screen_style": "action", "music_react": False},
               "tags": ["game", "play", "valorant", "cod", "fps", "gamer"]},
    "music video": {"type": "screen", "cat": "Sync", "look": {"smoothing": "normal", "saturation": 1.25,
                                                              "screen_style": "action", "music_react": True},
                    "tags": ["mv", "concert", "song video", "youtube music", "music videos", "screen music"]},
    "music": {"type": "music", "cat": "Music", "style": "spectrum", "tags": ["song", "spotify", "beat", "audio", "music sync", "songs"]},
    "music pulse": {"type": "music", "cat": "Music", "style": "pulse", "tags": ["bass", "club", "edm"]},
    "music vu": {"type": "music", "cat": "Music", "style": "vu", "palette": ["#00ff6a", "#b6ff00", "#ffd000", "#ff2a00"],
                 "tags": ["vu meter", "level meter", "equalizer"]},
    # -- Everyday
    "warm": {"cat": "Everyday", "palette": ["#ffb46b"], "motion": "static", "brightness": 0.75,
             "tags": ["warm light", "warm lights", "warm white", "2700k", "yellow light"]},
    "cool white": {"cat": "Everyday", "palette": ["#e8f0ff"], "motion": "static", "brightness": 0.8, "tags": ["white", "cool", "bright white"]},
    "natural white": {"cat": "Everyday", "palette": ["#ffd9b0"], "motion": "static", "brightness": 0.8,
                      "tags": ["natural", "neutral", "4000k", "neutral white"]},
    "study": {"cat": "Everyday", "palette": ["#fff1e0"], "motion": "static", "brightness": 0.9,
              "tags": ["focus", "reading", "read", "exam", "homework", "padhai", "concentrate"]},
    "work": {"cat": "Everyday", "palette": ["#f2f4ff", "#e6ecff"], "motion": "static", "brightness": 0.8,
             "tags": ["office", "productive", "meeting", "work mode"]},
    "coding": {"cat": "Everyday", "palette": ["#120a3a", "#2a1b6e", "#3b2f9e", "#0c5c78"], "motion": "drift", "speed": 0.15,
               "intensity": 0.35, "brightness": 0.55, "tags": ["code", "programming", "dev", "hacker", "developer"]},
    "relax": {"cat": "Everyday", "palette": ["#ff9a5a", "#ff7a59", "#c45a8a"], "motion": "breathe", "speed": 0.12,
              "intensity": 0.35, "brightness": 0.55, "tags": ["chill", "calm", "cozy", "lofi", "unwind", "rest"]},
    "night": {"cat": "Everyday", "palette": ["#3a0a00", "#5a1a05"], "motion": "static", "brightness": 0.18,
              "tags": ["sleep", "bedtime", "night light", "sona"]},
    # -- Nature
    "forest": {"cat": "Nature", "palette": ["#06290f", "#0f4d1f", "#2e7d32", "#66bb46", "#a5d66b"], "motion": "drift",
               "speed": 0.3, "intensity": 0.55, "brightness": 0.75, "accent": "#d8f5a2",
               "tags": ["nature", "jungle", "green", "trees", "woods", "forest dynamic"]},
    "wind": {"cat": "Nature", "palette": ["#16324f", "#2c5d7c", "#5f9fb8", "#9fd3df"], "motion": "wind", "speed": 0.55,
             "intensity": 0.8, "brightness": 0.7, "accent": "#e6fbff", "tags": ["breeze", "air", "windy", "blowing", "wind blowing", "hawa"]},
    "moonlight": {"cat": "Nature", "palette": ["#050d24", "#0d1d45", "#203a74", "#4a6fb0"], "motion": "twinkle", "speed": 0.25,
                  "intensity": 0.5, "brightness": 0.45, "accent": "#dbe7ff", "background": 0.7,
                  "tags": ["moon", "night sky", "stars", "starry", "midnight", "chand"]},
    "ocean": {"cat": "Nature", "palette": ["#011f3f", "#03396c", "#005b96", "#2a9df4", "#7fd7ff"], "motion": "ocean", "speed": 0.35,
              "intensity": 0.6, "brightness": 0.7, "tags": ["sea", "waves", "water", "beach", "underwater"]},
    "sunset": {"cat": "Nature", "palette": ["#2b1055", "#7b2a7d", "#d7385e", "#f27a3d", "#ffb347"], "motion": "drift", "speed": 0.15,
               "intensity": 0.4, "brightness": 0.7, "tags": ["golden hour", "dusk", "evening", "sunrise"]},
    "aurora": {"cat": "Nature", "palette": ["#003b2f", "#00a37a", "#3ef0a8", "#5b3fd6", "#a35bff"], "motion": "aurora", "speed": 0.4,
               "intensity": 0.7, "brightness": 0.75, "tags": ["northern lights", "borealis"]},
    "fire": {"cat": "Nature", "palette": ["#1a0000", "#7a0f00", "#d63a00", "#ff7b00", "#ffc24d"], "motion": "fire", "speed": 0.55,
             "intensity": 0.8, "brightness": 0.85, "tags": ["flame", "fireplace", "campfire", "aag"]},
    "candle": {"cat": "Nature", "palette": ["#ff7a1a", "#ff9b3d", "#ffb870"], "motion": "candle", "speed": 0.5, "intensity": 0.6,
               "brightness": 0.5, "tags": ["candlelight", "romantic", "dinner"]},
    # -- Fun / motion showcases
    "chase": {"cat": "Fun", "palette": ["#00e5ff", "#3a5cff", "#7a2cff"], "motion": "comet", "speed": 0.45, "tail": 0.35,
              "background": 0.0, "brightness": 0.95, "tags": ["comet", "running light", "moving light", "tail follow"]},
    "scanner": {"cat": "Fun", "palette": ["#ff1a1a"], "motion": "scanner", "speed": 0.5, "tail": 0.25, "background": 0.0,
                "brightness": 1.0, "tags": ["knight rider", "kitt", "bounce", "end to end", "larson"]},
    "fairy lights": {"cat": "Festival", "palette": ["#ff8a00", "#ffd000", "#ff3d6e", "#7ad7ff", "#9dff6a"], "motion": "twinkle",
                     "speed": 0.55, "intensity": 0.8, "brightness": 0.9, "background": 0.0,
                     "tags": ["serial lights", "jhalar", "string lights", "twinkle lights"]},
    "diwali": {"cat": "Festival", "palette": ["#ff6a00", "#ffb300", "#ff2e63", "#ffd54a"], "motion": "marquee",
               "overlay": "sparkle", "speed": 0.35, "count": 2, "brightness": 0.9, "background": 0.0, "accent": "#fff0b3",
               "tags": ["deepavali", "diya", "festival lights", "deepawali"]},
    "police": {"cat": "Fun", "palette": ["#ff0000", "#0030ff"], "motion": "flash", "speed": 0.75, "intensity": 0.9,
               "brightness": 1.0, "tags": ["siren", "emergency"]},
    "rainbow": {"cat": "Fun", "palette": ["#ff0000"], "motion": "rainbow", "speed": 0.3, "brightness": 0.8,
                "tags": ["rgb", "colorful", "colourful", "unicorn"]},
    "party": {"cat": "Fun", "palette": ["#ff0000"], "motion": "rainbow", "speed": 1.0, "brightness": 1.0,
              "tags": ["disco", "celebrate", "fun", "birthday"]},
    "cyberpunk": {"cat": "Fun", "palette": ["#ff00a0", "#7a00ff", "#00e5ff"], "motion": "wave", "speed": 0.2, "brightness": 0.8,
                  "tags": ["neon", "synthwave", "vaporwave", "retro"]},
}

CATEGORY_ORDER = ["Sync", "Music", "Everyday", "Nature", "Fun", "Festival", "Time", "Emotion", "Game", "Life",
                  "Action", "World Cup", "Colour cards"]
SOURCE_RANK = {"custom": 3, "halo": 2, "ambit": 1}


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return s[:40] or "scene"


def _halo_builtins():
    out = {}
    for key, sc in BUILTIN.items():
        d = dict(sc)
        d.update(key=key, title=key.title(), category=d.pop("cat", "Halo"), source="halo")
        out[key] = d
    return out


def _presets():
    out = {}
    try:
        data = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return out
    for s in data.get("scenes", []):
        out[s["key"]] = dict(s, tags=[s.get("category", "").lower()])
    for m in data.get("music", []):
        out[m["key"]] = {"key": m["key"], "title": m["title"], "category": "Music", "source": "ambit", "type": "music",
                         "style": m.get("style", "spectrum"), "palette": m.get("palette"), "breathe": m.get("breathe", False),
                         "tags": ["music", m["title"].lower() + " music"]}
    return out


def migrate_legacy():
    """Move scenes from the old single scenes.json into the custom folder (one file each)."""
    if not USER_SCENES_PATH.exists():
        return
    try:
        data = json.loads(USER_SCENES_PATH.read_text(encoding="utf-8"))
        for name, sc in data.items():
            if isinstance(sc, dict):
                sc = dict(sc, title=sc.get("title") or name.title())
                save_custom(sc)
        USER_SCENES_PATH.rename(USER_SCENES_PATH.with_suffix(".json.migrated"))
    except Exception:
        pass


def _customs():
    out = {}
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    for f in sorted(CUSTOM_DIR.glob("*.json")):
        try:
            sc = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(sc, dict):
            continue
        key = "custom:" + f.stem
        sc = dict(sc, key=key, title=sc.get("title") or sc.get("name") or f.stem, category="Custom", source="custom")
        sc.setdefault("tags", [])
        out[key] = sc
    return out


def load_all():
    migrate_legacy()
    out = {}
    out.update(_presets())
    out.update(_halo_builtins())
    out.update(_customs())
    return out


def save_custom(scene, key=None):
    """Write a custom scene file. Returns its key ('custom:<slug>')."""
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    sd = normalize_scene(scene)
    if sd.get("type") in ("screen", "music"):
        sd = dict(scene)
    slug = key.split(":", 1)[1] if key and key.startswith("custom:") else slugify(sd.get("title", "scene"))
    clean = {k: v for k, v in sd.items() if k not in ("key", "category", "source", "builtin", "name") and v is not None}
    (CUSTOM_DIR / f"{slug}.json").write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return "custom:" + slug


def delete_custom(key):
    if key.startswith("custom:"):
        p = CUSTOM_DIR / f"{key.split(':', 1)[1]}.json"
        if p.exists():
            p.unlink()
            return True
    return False


def find(scenes, text):
    """Key for a key or title (case-insensitive); prefers custom > halo > ambit."""
    t = str(text).strip().lower()
    if ":" in t and t in scenes:
        return t                                            # an exact namespaced key
    best, rank = None, -1
    for key, sc in scenes.items():
        if key == t or sc.get("title", "").lower() == t or key.split(":", 1)[-1] == t or \
                key.split(":", 1)[-1] == slugify(t):
            r = SOURCE_RANK.get(sc.get("source"), 0) - (1 if key.startswith("card:") else 0)
            if r > rank:
                best, rank = key, r
    return best


def categories(scenes):
    cats = {sc.get("category", "Other") for sc in scenes.values() if sc.get("source") != "custom"}
    return [c for c in CATEGORY_ORDER if c in cats] + sorted(cats - set(CATEGORY_ORDER))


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
    motion = random.choice([m for m in MOTIONS if m not in ("static", "rainbow", "candle", "fire", "paint", "flash")])
    return normalize_scene({"title": "Surprise", "palette": pal, "motion": motion,
                            "speed": random.uniform(0.15, 0.6), "intensity": random.uniform(0.4, 0.8),
                            "brightness": random.uniform(0.6, 0.9), "background": random.choice([0.0, 0.0, 0.15]),
                            "count": random.randint(1, 3), "tail": random.uniform(0.2, 0.5)})
