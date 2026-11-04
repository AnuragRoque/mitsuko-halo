"""Instant (no-AI) command understanding + search suggestions.

parse("forest 30%")   -> [{"scene": "forest"}, {"brightness": 0.3}]
parse("red breathe")  -> [{"scene_def": {... palette ["#ff0000"], motion "breathe"}}]
parse("warmer")       -> [{"warmth_delta": 0.25}]
"""
import difflib
import re
from dataclasses import dataclass, field

from .colorutil import COLOR_NAMES, kelvin_to_rgb, rgb_to_hex
from .effects import MOTIONS


@dataclass
class Suggestion:
    title: str
    subtitle: str = ""
    actions: list = field(default_factory=list)
    kind: str = "action"          # action | ai


MOTION_WORDS = {
    "breathe": "breathe", "breathing": "breathe", "pulse": "breathe", "pulsing": "breathe",
    "wave": "wave", "waves": "wave", "flow": "wave", "flowing": "wave",
    "drift": "drift", "dynamic": "drift", "moving": "drift", "alive": "drift", "animated": "drift",
    "twinkle": "twinkle", "sparkle": "twinkle", "sparkling": "twinkle", "glitter": "twinkle",
    "flicker": "candle", "flickering": "candle", "static": "static", "still": "static", "solid": "static",
}
SMOOTH_WORDS = {"soft": "soft", "smooth": "soft", "smoother": "soft", "softer": "soft", "normal": "normal",
                "balanced": "normal", "instant": "instant", "snappy": "instant", "responsive": "instant",
                "quick": "instant", "faster response": "instant"}
WHITE_TEMPS = {"warm white": 2700, "soft white": 3000, "neutral white": 4000, "daylight": 5500, "cool white": 6500}
FILLER = {"please", "pls", "plz", "make", "the", "lights", "light", "led", "leds", "strip", "set", "to", "mode",
          "it", "some", "a", "an", "give", "switch", "put", "into", "in", "with", "and", "for", "my", "me",
          "kar", "karo", "do", "de", "wala", "wali", "vibe", "vibes", "theme", "color", "colour", "colors",
          "colours", "lighting", "like", "now", "bit", "little", "turn", "change", "activate", "start", "use"}

_PCT = re.compile(r"(\d{1,3})\s*%")
_BRIGHT_NUM = re.compile(r"\b(?:brightness|bright|dim|level)\s*(?:to|at|=)?\s*(\d{1,3})\b")
_HEX = re.compile(r"#([0-9a-f]{6}|[0-9a-f]{3})\b")
_KELVIN = re.compile(r"\b(\d{4,5})\s*k\b")


def _has(text, *phrases):
    return any(re.search(r"\b" + re.escape(p) + r"\b", text) for p in phrases)


def _scene_keys(scenes):
    keys = []
    for name, sc in scenes.items():
        keys.append((name, name))
        for tag in sc.get("tags", []):
            keys.append((tag.lower(), name))
    return keys


def match_scene(text, scenes, cutoff=0.82):
    """Best scene for free text (phrase containment first, then typo-tolerant word match)."""
    best, best_score = None, 0.0
    words = [w for w in re.findall(r"[a-z0-9]+", text) if w not in FILLER]
    for key, name in _scene_keys(scenes):
        if re.search(r"\b" + re.escape(key) + r"\b", text):
            score = 1.0 + len(key) / 100.0                       # longer phrase wins
        else:
            kw = key.split()
            if len(kw) == 1 and words:
                score = max(difflib.SequenceMatcher(None, kw[0], w).ratio() for w in words)
                if score < cutoff or len(kw[0]) < 4:
                    continue
            else:
                continue
        if score > best_score:
            best, best_score = name, score
    return best


def _colors_in(text):
    found = []
    t = text
    for m in _HEX.finditer(t):
        found.append((m.start(), "#" + m.group(1)))
    for m in _KELVIN.finditer(t):
        found.append((m.start(), rgb_to_hex(kelvin_to_rgb(int(m.group(1))))))
    for name, k in WHITE_TEMPS.items():
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", t):
            found.append((m.start(), rgb_to_hex(kelvin_to_rgb(k))))
            t = t[:m.start()] + " " * len(name) + t[m.end():]
    for name in sorted(COLOR_NAMES, key=len, reverse=True):
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", t):
            found.append((m.start(), COLOR_NAMES[name]))
            t = t[:m.start()] + " " * len(name) + t[m.end():]
    return [c for _, c in sorted(found)]


def parse(text, scenes):
    """Return (actions, label) or (None, None) when the text isn't understood."""
    raw = text
    t = " " + re.sub(r"\s+", " ", text.lower().strip()) + " "
    t = t.replace("colour", "color")
    if not t.strip():
        return None, None
    acts = []

    # power
    if _has(t, "off", "turn off", "switch off", "lights off", "band karo", "band kar", "band kardo", "shut"):
        return [{"power": False}], "Off"
    if t.strip() in ("on", "turn on", "lights on", "switch on", "chalu", "start"):
        return [{"power": True}], "On"
    if _has(t, "toggle"):
        return [{"toggle_power": True}], "Toggle"

    # surprise
    if _has(t, "surprise", "random", "shuffle", "anything", "kuch bhi", "kuchh bhi"):
        acts.append({"random": True})

    # brightness
    m = _PCT.search(t) or _BRIGHT_NUM.search(t)
    if m:
        acts.append({"brightness": max(1, min(100, int(m.group(1)))) / 100.0})
    elif _has(t, "max brightness", "full brightness", "maximum", "max", "brightest"):
        acts.append({"brightness": 1.0})
    elif _has(t, "half"):
        acts.append({"brightness": 0.5})
    elif _has(t, "brighter", "more bright", "increase brightness", "brightness up", "lighter", "tez"):
        acts.append({"brightness_delta": 0.15})
    elif _has(t, "dimmer", "darker", "less bright", "decrease brightness", "brightness down", "dim", "kam"):
        acts.append({"brightness_delta": -0.15})

    # white balance / saturation
    if _has(t, "warmer", "more warm"):
        acts.append({"warmth_delta": 0.25})
    elif _has(t, "cooler", "colder", "more cool"):
        acts.append({"warmth_delta": -0.25})
    if _has(t, "more vivid", "vivid", "punchy", "more saturated", "saturated", "more color"):
        acts.append({"saturation_delta": 0.15})
    elif _has(t, "less saturated", "pastel", "muted", "natural", "less color"):
        acts.append({"saturation_delta": -0.15})

    # responsiveness (screen sync)
    for w, v in SMOOTH_WORDS.items():
        if _has(t, w):
            acts.append({"smoothing": v})
            break

    # effect speed
    if _has(t, "faster", "speed up", "quicker"):
        acts.append({"speed_delta": 0.2})
    elif _has(t, "slower", "slow down", "calmer"):
        acts.append({"speed_delta": -0.2})

    motion = None
    for w, v in MOTION_WORDS.items():
        if _has(t, w):
            motion = v
            break

    colors = _colors_in(t)
    scene = None if colors else match_scene(t, scenes)
    if _has(t, "music", "song", "spotify", "beat") and not scene:
        scene = "music"

    if colors:
        mo = motion or "static"
        sd = {"name": raw.strip()[:30] or "custom", "palette": colors[:6], "motion": mo,
              "speed": 0.35 if not _has(t, "slow") else 0.15, "intensity": 0.55,
              "brightness": 0.85 if mo != "static" else 0.8}
        if len(colors) == 1 and mo not in ("static", "breathe", "candle"):
            sd["palette"] = _shades(colors[0])
        acts.insert(0, {"scene_def": sd})
    elif scene:
        sc = scenes.get(scene, {})
        if motion and sc.get("type", "dynamic") == "dynamic" and motion != sc.get("motion"):
            sd = dict(scenes[scene])
            sd["motion"] = motion
            acts.insert(0, {"scene_def": sd})
        else:
            acts.insert(0, {"scene": scene})
    elif motion and motion in MOTIONS:
        acts.insert(0, {"motion": motion})

    if not acts:
        return None, None
    return acts, describe(acts)


def _shades(hex_color):
    from .colorutil import hex_to_rgb
    r, g, b = hex_to_rgb(hex_color)
    return [rgb_to_hex((r * k, g * k, b * k)) for k in (0.25, 0.55, 1.0)] + [
        rgb_to_hex((min(1, r * 0.7 + 0.3), min(1, g * 0.7 + 0.3), min(1, b * 0.7 + 0.3)))]


def describe(acts):
    parts = []
    for a in acts:
        if "scene" in a:
            parts.append(str(a["scene"]).title())
        elif "scene_def" in a:
            sd = a["scene_def"]
            parts.append(f"{' + '.join(sd['palette'][:3])} {sd.get('motion', 'static')}")
        elif "random" in a:
            parts.append("Surprise me")
        elif "brightness" in a:
            parts.append(f"{round(a['brightness'] * 100)}%")
        elif "brightness_delta" in a:
            parts.append("Brighter" if a["brightness_delta"] > 0 else "Dimmer")
        elif "warmth_delta" in a:
            parts.append("Warmer" if a["warmth_delta"] > 0 else "Cooler")
        elif "saturation_delta" in a:
            parts.append("More vivid" if a["saturation_delta"] > 0 else "Softer colours")
        elif "smoothing" in a:
            parts.append(f"{a['smoothing'].title()} response")
        elif "speed_delta" in a:
            parts.append("Faster" if a["speed_delta"] > 0 else "Slower")
        elif "motion" in a:
            parts.append(a["motion"].title())
        elif "power" in a:
            parts.append("On" if a["power"] else "Off")
    return " · ".join(parts)


_VOCAB_EXTRA = {"on", "off", "brighter", "dimmer", "darker", "dim", "warmer", "cooler", "max", "half", "vivid",
                "faster", "slower", "slow", "fast", "surprise", "random", "brightness", "speed", "sync", "mode", "screen"}


def is_creative(text, scenes):
    """True for descriptive requests ('a rainy night in tokyo') that deserve the AI."""
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in FILLER and len(w) > 1]
    if len(words) < 3:
        return False
    vocab = set(_VOCAB_EXTRA) | set(MOTION_WORDS) | set(SMOOTH_WORDS)
    for name, sc in scenes.items():
        vocab.update(name.split())
        for tag in sc.get("tags", []):
            vocab.update(tag.lower().split())
    for name in COLOR_NAMES:
        vocab.update(name.split())
    unknown = [w for w in words if w not in vocab]
    return len(unknown) >= 2


DEFAULT_SUGGESTIONS = [
    ("Screen sync", "match the monitor", [{"scene": "screen"}]),
    ("Movie", "screen sync, soft & cinematic", [{"scene": "movie"}]),
    ("Music", "react to whatever is playing", [{"scene": "music"}]),
    ("Warm", "cosy warm white", [{"scene": "warm"}]),
    ("Study", "bright neutral focus light", [{"scene": "study"}]),
    ("Coding", "deep blue/purple, gently moving", [{"scene": "coding"}]),
    ("Surprise me", "a fresh random scene", [{"random": True}]),
    ("Off", "fade the lights out", [{"power": False}]),
]


def suggest(text, scenes, ai_enabled=False, limit=7):
    t = text.lower().strip()
    if not t:
        return [Suggestion(a, b, c) for a, b, c in DEFAULT_SUGGESTIONS]
    out = []
    creative = ai_enabled and is_creative(text, scenes)
    if creative:
        out.append(Suggestion(f"Ask AI: “{text.strip()}”", "Enter · designs a new scene", [], kind="ai"))
    acts, label = parse(text, scenes)
    if acts:
        out.append(Suggestion(label, "press Enter" if not creative else "instant match", acts))
    seen = {a.get("scene") for s in out for a in s.actions if isinstance(a, dict)}
    ranked = []
    for name, sc in scenes.items():
        keys = [name] + [k.lower() for k in sc.get("tags", [])]
        score = 0.0
        for k in keys:
            if k.startswith(t):
                score = max(score, 0.95 if k == name else 0.85)
            elif t in k:
                score = max(score, 0.7)
            else:
                score = max(score, difflib.SequenceMatcher(None, t, k).ratio() * 0.8)
        if score >= 0.45 and name not in seen:
            kind = sc.get("type", "dynamic")
            sub = {"screen": "screen sync", "music": "music sync"}.get(kind, sc.get("motion", "static"))
            ranked.append((score, Suggestion(name.title(), sub + ("" if sc.get("builtin", True) else " · saved"),
                                             [{"scene": name}])))
    ranked.sort(key=lambda x: -x[0])
    out += [s for _, s in ranked][: limit - len(out) - (1 if ai_enabled else 0)]
    if ai_enabled and len(t) > 2 and not creative:
        out.append(Suggestion(f"Ask AI: “{text.strip()}”", "Shift+Enter · creates a new scene", [], kind="ai"))
    return out[:limit]
