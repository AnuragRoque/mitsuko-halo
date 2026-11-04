"""Local control API on 127.0.0.1 (also used for single-instance handling).

GET  /ping            -> {"ok": true, "app": "halo"}
GET  /state           -> engine snapshot
POST /command {text}  -> parse (+AI fallback) and apply
POST /actions {actions: [...]}
POST /show            -> open the command bar
POST /open            -> open the Halo Studio window
POST /quit            -> quit Halo (lights off)
"""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("halo.server")


class ApiServer(threading.Thread):
    def __init__(self, controller, port, on_show=None, on_quit=None, on_open=None, on_snapshot=None):
        super().__init__(name="halo-api", daemon=True)
        self.controller = controller
        self.port = port
        self.on_show = on_show
        self.on_quit = on_quit
        self.on_open = on_open
        self.on_snapshot = on_snapshot
        self.httpd = None

    def run(self):
        ctrl, on_show, on_quit, on_open = self.controller, self.on_show, self.on_quit, self.on_open
        on_snapshot = self.on_snapshot

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                if not n:
                    return {}
                try:
                    return json.loads(self.rfile.read(n))
                except Exception:
                    return {}

            def do_GET(self):
                if self.path == "/ping":
                    self._send(200, {"ok": True, "app": "halo"})
                elif self.path == "/state":
                    self._send(200, ctrl.engine.snapshot())
                else:
                    self._send(404, {"ok": False})

            def do_POST(self):
                b = self._body()
                if self.path == "/command":
                    ok, label = ctrl.run_text(str(b.get("text", "")), allow_ai=b.get("ai", True))
                    self._send(200, {"ok": ok, "label": label})
                elif self.path == "/actions":
                    self._send(200, {"ok": True, "label": ctrl.apply(b.get("actions", []))})
                elif self.path == "/show":
                    if on_show:
                        on_show()
                    self._send(200, {"ok": True})
                elif self.path == "/open":
                    if on_open:
                        on_open()
                    self._send(200, {"ok": True})
                elif self.path == "/snapshot":
                    if on_snapshot and b.get("path"):
                        on_snapshot(str(b.get("page", "")), str(b["path"]))
                    self._send(200, {"ok": True})
                elif self.path == "/quit":
                    self._send(200, {"ok": True})
                    if on_quit:
                        on_quit()
                else:
                    self._send(404, {"ok": False})

        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
            log.info("API on http://127.0.0.1:%d", self.port)
            self.httpd.serve_forever()
        except OSError as e:
            log.warning("API server not started: %s", e)

    def shutdown(self):
        if self.httpd:
            self.httpd.shutdown()
