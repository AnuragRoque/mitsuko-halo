"""Optional AI brain: turns free text into Halo actions (JSON). Pluggable providers.

provider = "claude_code"  -> runs the local `claude -p` CLI (uses your Claude Pro login, no API key)
provider = "openai"       -> OpenAI Chat Completions with ai.openai_api_key
provider = "ollama"       -> local model via http://127.0.0.1:11434
provider = "none"         -> disabled
"""
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import urllib.error
import urllib.request

from .colorutil import is_hex
from .config import APP_DIR
from .effects import MOTION_INFO, MOTIONS, OVERLAYS
from .scenes import find as find_scene

log = logging.getLogger("halo.ai")

SYSTEM = """You control "Halo", an 80-LED ambient light strip around a PC monitor.
Reply with ONLY one JSON object (no prose, no code fences):
{"say": "<short confirmation, max 8 words>", "actions": [ ... ]}

Allowed actions (use only what is needed):
  {"power": true|false}
  {"scene": "<title of an existing scene, e.g. one of: %(scenes)s>"}
  {"scene_def": {"title": "<1-3 words>", "palette": ["#rrggbb", ... 1-6 colours],
                 "motion": "<one of: %(motions)s>", "overlay": "<one of: %(overlays)s>",
                 "speed": 0-1, "intensity": 0-1, "brightness": 0-1,
                 "background": 0-1, "tail": 0-1, "count": 1-8, "direction": "cw"|"ccw"|"mirror",
                 "accent": "#rrggbb"}, "save": true}
  {"mode": "screen"}                       sync to the monitor picture
  {"mode": "music", "style": "spectrum"|"pulse"|"vu"|"random"}
  {"brightness": 0-1}  {"warmth": -1..1}  {"saturation": 0.5-2}  {"smoothing": "soft"|"normal"|"instant"}
  Tweak the running scene: {"background": 0} (other LEDs fully off), {"tail": 0-1}, {"count": n},
  {"direction": ...}, {"speed": 0-1}, {"overlay": ...}

Motions: %(motion_help)s
background = brightness of the LEDs that are not lit by moving lights/sparkles; 0 = OFF. Use 0
whenever the user wants "others off", fairy/serial lights, a single moving light, etc.
Avoid near-white colours unless the user asks for white.
Prefer an existing scene when it clearly fits. For creative or descriptive requests, design a
scene_def with a palette and motion that really evoke it and set "save": true.
"""


def build_prompt(text, scenes, state):
    titles = sorted({sc.get("title", k) for k, sc in scenes.items() if sc.get("source") in ("halo", "custom")})
    cats = sorted({sc.get("category", "") for sc in scenes.values() if sc.get("source") == "ambit"})
    motion_help = "; ".join(f"{k}={v[1]}" for k, v in MOTION_INFO.items())
    return SYSTEM % {"scenes": ", ".join(titles) + f" (plus Ambit presets in: {', '.join(cats)})",
                     "motions": ", ".join(MOTIONS), "overlays": ", ".join(OVERLAYS), "motion_help": motion_help} + \
        f"\nCurrent state: {json.dumps(state)}\nUser request: {text}\n"


def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        raise ValueError(f"no JSON in reply: {text[:200]!r}")
    return json.loads(text[i:j + 1])


def _num(v, lo, hi, default=None):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def sanitize(obj, scenes):
    """Keep only valid, clamped actions."""
    out = []
    for a in obj.get("actions", []) if isinstance(obj, dict) else []:
        if not isinstance(a, dict):
            continue
        c = {}
        if isinstance(a.get("power"), bool):
            c["power"] = a["power"]
        if isinstance(a.get("scene"), str):
            key = find_scene(scenes, a["scene"])
            if key:
                c["scene"] = key
        sd = a.get("scene_def")
        if isinstance(sd, dict):
            pal = [p for p in sd.get("palette", []) if is_hex(p)][:6]
            if pal:
                title = sd.get("title") or sd.get("name") or "ai scene"
                c["scene_def"] = {
                    "title": re.sub(r"[^a-zA-Z0-9 \-]", "", str(title))[:30] or "ai scene",
                    "palette": pal,
                    "motion": sd.get("motion") if sd.get("motion") in MOTIONS else "drift",
                    "overlay": sd.get("overlay") if sd.get("overlay") in OVERLAYS else "none",
                    "direction": sd.get("direction") if sd.get("direction") in ("cw", "ccw", "mirror") else "cw",
                    "speed": _num(sd.get("speed"), 0, 1, 0.35),
                    "intensity": _num(sd.get("intensity"), 0, 1, 0.5),
                    "brightness": _num(sd.get("brightness"), 0.05, 1, 0.75),
                    "background": _num(sd.get("background"), 0, 1, 0.0),
                    "tail": _num(sd.get("tail"), 0, 1, 0.3),
                    "count": int(_num(sd.get("count"), 1, 8, 1)),
                    "accent": sd.get("accent") if is_hex(sd.get("accent", "")) else pal[-1],
                }
                c["save"] = bool(a.get("save", True))
        if a.get("mode") in ("screen", "music"):
            c["mode"] = a["mode"]
            if a.get("style") in ("spectrum", "pulse", "vu", "random"):
                c["style"] = a["style"]
        for k, lo, hi in (("background", 0, 1), ("tail", 0, 1), ("speed", 0, 1)):
            if "scene_def" not in c and k in a:
                v = _num(a.get(k), lo, hi)
                if v is not None:
                    c[k] = v
        if "scene_def" not in c:
            if a.get("direction") in ("cw", "ccw", "mirror"):
                c["direction"] = a["direction"]
            if a.get("overlay") in OVERLAYS:
                c["overlay"] = a["overlay"]
            if "count" in a and _num(a.get("count"), 1, 8) is not None:
                c["count"] = int(_num(a["count"], 1, 8))
        for k, lo, hi in (("brightness", 0.02, 1), ("warmth", -1, 1), ("saturation", 0.3, 2)):
            v = _num(a.get(k), lo, hi)
            if v is not None:
                c[k] = v
        if a.get("smoothing") in ("soft", "normal", "instant"):
            c["smoothing"] = a["smoothing"]
        if c:
            out.append(c)
    say = str(obj.get("say", ""))[:60] if isinstance(obj, dict) else ""
    return out, say


# ----------------------------------------------------------------- providers
def _claude_exe():
    exe = shutil.which("claude")
    if exe:
        return exe
    p = pathlib.Path.home() / ".local" / "bin" / "claude.exe"
    return str(p) if p.exists() else None


def ask_claude_code(prompt, cfg):
    exe = _claude_exe()
    if not exe:
        raise RuntimeError("Claude Code CLI ('claude') not found")
    cmd = [exe, "-p", prompt, "--output-format", "json"]
    if cfg.get("claude_model"):
        cmd += ["--model", cfg["claude_model"]]
    work = APP_DIR / "ai-workdir"
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, cwd=str(work), capture_output=True, text=True, encoding="utf-8",
                       timeout=cfg.get("timeout", 90), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 and not r.stdout.strip():
        raise RuntimeError(f"claude exited {r.returncode}: {r.stderr.strip()[:300]}")
    env = json.loads(r.stdout)
    if env.get("is_error"):
        raise RuntimeError(str(env.get("result", "claude error"))[:300])
    return env.get("result", "")


def ask_openai(prompt, cfg):
    key = cfg.get("openai_api_key") or os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise RuntimeError("No OpenAI API key (set ai.openai_api_key in config.json)")
    body = {"model": cfg.get("openai_model", "gpt-4o-mini"),
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}, "temperature": 0.7}
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=cfg.get("timeout", 90)) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenAI HTTP {e.code}: {e.read()[:300]!r}") from None
    return data["choices"][0]["message"]["content"]


def ask_ollama(prompt, cfg):
    body = {"model": cfg.get("ollama_model", "qwen3.5:0.8b"), "stream": False, "format": "json",
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=cfg.get("timeout", 90)) as resp:
            data = json.loads(resp.read())
    except urllib.error.URLError as e:
        raise RuntimeError(f"Ollama not reachable ({e.reason}); start it with 'ollama serve'") from None
    return data["message"]["content"]


PROVIDERS = {"claude_code": ask_claude_code, "openai": ask_openai, "ollama": ask_ollama}

GEN_PROMPT = """Design ONE ambient-light scene for an 80-LED strip around a PC monitor.
Reply with ONLY a JSON object (no prose, no code fences) with exactly these keys:
{"title": "<1-3 words>", "motion": "<one of: %(motions)s>", "overlay": "<one of: %(overlays)s>",
 "direction": "cw"|"ccw"|"mirror", "palette": ["#rrggbb", ... 1-6 colours], "accent": "#rrggbb",
 "speed": 0-1, "intensity": 0-1, "brightness": 0-1, "background": 0-1, "tail": 0-1, "count": 1-8}
Motions: %(motion_help)s
Overlays: none, breathe (slow pulse), sparkle (random sparkles in the accent colour), flicker, rise
(fills up from the bottom), marquee (marching), northstar (bright star at the top).
background = brightness of LEDs not lit by moving lights/sparkles (0 = fully off).
tail = tail/band length for comet, scanner, rebound, shuttle. count = number of moving lights/bands.
Choose colours and motion that truly evoke the description. Avoid near-white unless asked.
Description: %(text)s
"""


def generate_scene(text, cfg_ai):
    """Ask the AI for a complete editor scene. Returns a normalized scene dict (not saved)."""
    from .effects import normalize_scene
    fn = PROVIDERS.get(cfg_ai.get("provider"))
    if fn is None:
        raise RuntimeError("AI is off - pick a provider in Settings")
    prompt = GEN_PROMPT % {"motions": ", ".join(MOTIONS), "overlays": ", ".join(OVERLAYS), "text": text,
                           "motion_help": "; ".join(f"{k}={v[1]}" for k, v in MOTION_INFO.items() if k != "paint")}
    reply = fn(prompt, cfg_ai)
    log.info("AI scene reply: %s", reply[:400])
    obj = extract_json(reply)
    if isinstance(obj.get("scene_def"), dict):
        obj = obj["scene_def"]
    pal = [p for p in obj.get("palette", []) if is_hex(p)][:6]
    if not pal:
        raise RuntimeError("AI reply had no usable colours")
    clean = {
        "title": re.sub(r"[^a-zA-Z0-9 \-]", "", str(obj.get("title") or text))[:30] or "AI scene",
        "palette": pal,
        "motion": obj.get("motion") if obj.get("motion") in MOTIONS and obj.get("motion") != "paint" else "drift",
        "overlay": obj.get("overlay") if obj.get("overlay") in OVERLAYS else "none",
        "direction": obj.get("direction") if obj.get("direction") in ("cw", "ccw", "mirror") else "cw",
        "accent": obj.get("accent") if is_hex(obj.get("accent", "")) else pal[-1],
        "speed": _num(obj.get("speed"), 0, 1, 0.35), "intensity": _num(obj.get("intensity"), 0, 1, 0.5),
        "brightness": _num(obj.get("brightness"), 0.05, 1, 0.8), "background": _num(obj.get("background"), 0, 1, 0.0),
        "tail": _num(obj.get("tail"), 0, 1, 0.3), "count": int(_num(obj.get("count"), 1, 8, 1)),
    }
    return normalize_scene(clean)


def enabled(cfg_ai):
    return cfg_ai.get("provider") in PROVIDERS


def ask(text, scenes, state, cfg_ai):
    """Returns (actions, say). Raises RuntimeError on failure."""
    fn = PROVIDERS.get(cfg_ai.get("provider"))
    if fn is None:
        raise RuntimeError("AI is disabled (set ai.provider in config.json)")
    reply = fn(build_prompt(text, scenes, state), cfg_ai)
    log.info("AI reply: %s", reply[:500])
    actions, say = sanitize(extract_json(reply), scenes)
    if not actions:
        raise RuntimeError("AI reply had no usable actions")
    return actions, say
