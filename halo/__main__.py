"""python -m halo            start Halo (or open the command bar if it is already running)
python -m halo warm 40%   send a command to the running Halo
"""
import json
import logging
import logging.handlers
import subprocess
import sys
import time
import urllib.request

from .config import LOG_PATH, Config


def _call(port, path, payload=None, timeout=0.6):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _running(port):
    try:
        return _call(port, "/ping").get("app") == "halo"
    except Exception:
        return False


def _setup_logging():
    h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handlers = [h]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _close_ambit():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Ambit.exe", "/NH"], capture_output=True, text=True,
                       creationflags=flags)
    if "Ambit.exe" in r.stdout:
        logging.getLogger("halo").info("closing Ambit (it holds the LED port)")
        subprocess.run(["taskkill", "/F", "/IM", "Ambit.exe"], capture_output=True, creationflags=flags)
        time.sleep(1.0)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    tray_only = "--tray" in argv
    argv = [a for a in argv if a != "--tray"]
    cfg = Config()
    port = cfg["api_port"]
    if _running(port):
        try:   # we were launched by the user, so we may hand foreground rights to Halo
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass
        if argv:
            res = _call(port, "/command", {"text": " ".join(argv)}, timeout=120)
            print(("OK: " if res.get("ok") else "") + res.get("label", ""))
        elif not tray_only:
            _call(port, "/open", {})
        return 0
    if argv:
        print("Halo is not running. Start it first: python -m halo")
        return 1

    _setup_logging()
    try:   # own taskbar identity, so Windows shows our icon instead of Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Mitsuko.Halo")
    except Exception:
        pass
    log = logging.getLogger("halo")
    log.info("Halo starting")
    if cfg["close_ambit"]:
        _close_ambit()

    from .controller import Controller
    from .engine import Engine
    from .ui import run_ui

    engine = Engine(cfg)
    engine.start()
    ctrl = Controller(engine, cfg)
    try:
        return run_ui(engine, ctrl, cfg, show_window=not tray_only)
    finally:
        engine.stop()
        cfg.save()
        log.info("Halo stopped")


if __name__ == "__main__":
    sys.exit(main())
