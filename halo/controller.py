"""One entry point for text commands: instant parser first, AI as fallback."""
import logging

from . import ai, commands

log = logging.getLogger("halo.controller")

HELP = "Try: warm 40% · movie · forest · music · red breathe · surprise me · off"


class Controller:
    def __init__(self, engine, cfg):
        self.engine = engine
        self.cfg = cfg

    @property
    def ai_enabled(self):
        return ai.enabled(self.cfg["ai"])

    def suggest(self, text):
        return commands.suggest(text, self.engine.scenes, self.ai_enabled)

    def apply(self, actions):
        return self.engine.apply(actions)

    def run_text(self, text, allow_ai=True):
        if allow_ai and self.ai_enabled and commands.is_creative(text, self.engine.scenes):
            ok, label = self.ask_ai(text)
            if ok:
                return ok, label
        acts, _ = commands.parse(text, self.engine.scenes)
        if acts:
            return True, self.engine.apply(acts)
        if allow_ai and self.ai_enabled:
            return self.ask_ai(text)
        return False, "Didn't get that. " + HELP

    def ask_ai(self, text):
        snap = self.engine.snapshot()
        state = {k: snap[k] for k in ("power", "mode", "scene", "brightness", "smoothing")}
        try:
            acts, say = ai.ask(text, self.engine.scenes, state, self.cfg["ai"])
        except Exception as e:
            log.warning("AI failed: %s", e)
            return False, f"AI: {e}"
        label = self.engine.apply(acts)
        return True, say or label
