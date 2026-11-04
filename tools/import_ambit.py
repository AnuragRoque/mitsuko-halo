"""Convert Ambit's built-in presets into Halo's scene format (halo/presets/ambit.json).

Run once (already done); Halo keeps the result, so it works even if Ambit is uninstalled:
    python tools/import_ambit.py ["C:/Program Files/Ambit/data/flutter_assets/assets/config"]
"""
import json
import pathlib
import re
import sys

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\Ambit\data\flutter_assets\assets\config")
OUT = pathlib.Path(__file__).resolve().parents[1] / "halo" / "presets" / "ambit.json"

CATEGORY = {"scene_world_cup": "World Cup", "scene_time": "Time", "scene_scene": "Nature", "scene_emotion": "Emotion",
            "scene_game": "Game", "scene_festival": "Festival", "scene_life": "Life", "scene_action": "Action"}

# Ambit colour template -> Halo motion
COLOR_T = {
    "DefaultTemplateName": "gradient", "SymmetryColorTemplate": "symmetry",
    "AllOneStaticColorFlowTemplate": "flow", "AllOneDynamicColorFlowTemplate": "flow",
    "AllOneDynamicColorTemplate": "flow", "AllOneStaticColorTemplate": "static",
    "ReboundColorTemplate": "rebound", "OpenCloseColorTemplate": "open_close",
    "OpenCloseCenterColorTemplate": "open_close", "GradientTransitionColorTemplate": "gradient",
    "FlashColorTemplate": "flash", "ShuttleColorTemplate": "shuttle", "RollingFloatColorTemplate": "rolling",
    "TwoSideDynamicColorTemplate": "two_side", "RandomDynamicIndexColorTemplate": "random",
    "RollingBallColorTemplate": "comet",
}
# Ambit effect template -> Halo overlay
EFFECT_T = {"TwoSidesUpTemplate": "rise", "BreatheLightSceneTemplate": "breathe", "SparkleSceneTemplate": "sparkle",
            "MarqueeSceneTemplate": "marquee", "FlickeringSceneTemplate": "flicker",
            "NorthStarSceneTemplate": "northstar"}
MUSIC_STYLE = {"TwoSideDynamicColorTemplate": "vu", "AllOneDynamicColorTemplate": "pulse",
               "SymmetryColorTemplate": "spectrum", "RandomDynamicIndexColorTemplate": "random",
               "GradientTransitionColorTemplate": "spectrum"}


def hexes(cols):
    return ["#%02x%02x%02x" % (c["r"], c["g"], c["b"]) for c in cols]


def title(name):
    name = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", name).replace("_", " ")
    return name[:1].upper() + name[1:]


def main():
    scenes = json.loads((SRC / "sceneConfig.json").read_text(encoding="utf-8"))["scenes"]
    cards = json.loads((SRC / "colorCardConfig.json").read_text(encoding="utf-8"))["colorCard"]
    music = json.loads((SRC / "musicConfig.json").read_text(encoding="utf-8"))["musics"]
    out = {"source": "Ambit 3.8.0", "scenes": [], "music": []}
    for s in scenes:
        motion = COLOR_T.get(s["colorTransform"], "gradient")
        out["scenes"].append({
            "key": "ambit:" + s["name"].lower(), "title": title(s["name"]),
            "category": CATEGORY.get(s.get("classify"), "Ambit"), "source": "ambit",
            "palette": hexes(s["colors"]), "motion": motion,
            "overlay": EFFECT_T.get(s["effectTransform"], "none"),
            "speed": round(max(0.05, min(1.0, s.get("speed", 50) / 100.0)), 2),
            "intensity": 0.65 if s["colorTransform"].startswith("AllOneDynamic") else 0.5,
            "brightness": 0.85, "background": 0.0, "tail": 0.3,
            "count": 3 if motion == "shuttle" else 1,
        })
    for c in cards:
        out["scenes"].append({
            "key": "card:" + c["name"].lower(), "title": title(c["name"]), "category": "Colour cards",
            "source": "ambit", "palette": hexes(c["colorRgbList"]), "motion": "static", "brightness": 0.85,
        })
    for m in music:
        out["music"].append({"key": "music:" + m["name"].lower(), "title": m["name"],
                             "style": MUSIC_STYLE.get(m["colorTransform"], "spectrum"),
                             "palette": hexes(m["colors"]),
                             "breathe": m["effectTransform"] == "BreatheMusicTemplate"})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {OUT}: {len(out['scenes'])} scenes/cards, {len(out['music'])} music presets")


if __name__ == "__main__":
    main()
