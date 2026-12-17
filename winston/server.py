"""A private web server on this PC only, which the Winston window talks to.

It listens on 127.0.0.1 (never the network) and every request must carry a random token that
only the window is given, so other programs and web pages can't read or change anything.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import settings_ui, system, usage
from .config import CONFIG_PATH, ROOT

UI_FILE = Path(__file__).parent / "ui" / "index.html"
BILLING_URL = "https://platform.claude.com/settings/billing"


class WindowServer:
    def __init__(self, app):
        self.app = app
        self.token = secrets.token_urlsafe(24)
        self.focus_requests = 0
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/app/{self.token}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    # ---- what the window shows -------------------------------------------------

    def state(self) -> dict:
        app, cfg = self.app, self.app.cfg
        overlay_state, overlay_text = getattr(app.overlay, "state", ("idle", ""))
        model = next((m for m in settings_ui.MODELS if m["id"] == cfg.claude_model), None)
        key = system.key_label
        return {
            "name": app.name,
            "focus": self.focus_requests,  # the page replays its opening animation when this changes
            "status": {
                "state": overlay_state, "text": overlay_text,
                "mic": bool(app.handsfree.active),
                "conversation": bool(app.handsfree.active and app._in_session(time.monotonic())),
                "ready": app.tts is not None,
                "key": bool(os.environ.get("ANTHROPIC_API_KEY")),
                "hearing": "graphics card" if getattr(app.stt, "device", "") == "cuda" else "processor",
            },
            "model": {"id": cfg.claude_model, "label": model["label"] if model else cfg.claude_model,
                      "effort": cfg.claude_effort, "fast": bool(cfg.claude_fast)},
            "usage": {**usage.summary(), "daily": usage.daily(14)},
            "activity": list(app.activity),
            "settings": settings_ui.current(cfg),
            "pages": settings_ui.PAGES,
            "models": settings_ui.MODELS,
            "voices": settings_ui.voices(app),
            "hotkeys": [
                ["Talk to " + app.name, "hold " + key(cfg.hotkey_assistant)], ["Dictate into any app", "hold " + key(cfg.hotkey_dictate)],
                ["Read selected text aloud", key(cfg.hotkey_read_selection)], ["Microphone on / off", key(cfg.hotkey_listen)],
                ["New conversation", key(cfg.hotkey_new_chat)], ["Open this window", key(cfg.hotkey_settings)], ["Stop everything", "esc"],
            ],
            "shortcut_label": system.SHORTCUT_LABEL,
            "computer": "Mac" if system.MAC else "PC",
        }

    def save(self, body: dict) -> dict:
        try:
            values = settings_ui.validate(body.get("values") or {})
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        settings_ui.save_overrides(values)
        if body.get("restart"):
            threading.Timer(0.4, lambda: self.app.restart(reopen_window=True)).start()  # after the reply is sent
            return {"ok": True, "message": "Restarting..."}
        return {"ok": True, "message": "Saved. Restart Winston to apply."}

    def action(self, name: str) -> dict:
        app = self.app
        if name == "mic":
            app.jobs.put(app._toggle_listening)
        elif name == "new_chat":
            app._new_chat()
            app.activity.clear()
        elif name == "stop":
            app.stop_everything()
        elif name == "shortcuts":
            try:
                made = settings_ui.make_shortcuts()
            except Exception as exc:
                return {"ok": False, "message": f"Couldn't create the shortcuts: {exc}"}
            where = "Start menu and desktop" if system.WINDOWS else "a Winston file on your desktop; double-click it to start"
            return {"ok": True, "message": f"Added {where}."}
        elif name == "open_log":
            return self._open(ROOT / "winston.log")
        elif name == "open_config":
            return self._open(CONFIG_PATH)
        elif name == "open_folder":
            system.open_target(str(app.workspace_path()))
        elif name == "billing":
            system.open_target(BILLING_URL)
        elif name == "show":
            app.open_settings()
        elif name == "restart":
            threading.Timer(0.4, lambda: app.restart(reopen_window=True)).start()
        elif name == "quit":
            threading.Timer(0.4, app.quit).start()
        else:
            return {"ok": False, "message": "Unknown action."}
        return {"ok": True, "message": ""}

    @staticmethod
    def _open(path: Path) -> dict:
        if not path.exists():
            return {"ok": False, "message": f"{path.name} doesn't exist yet."}
        system.open_in_editor(path)
        return {"ok": True, "message": ""}

    # ---- plumbing -------------------------------------------------------------

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep the console for the conversation
                pass

            def _send(self, code: int, body: bytes, kind: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, data, code: int = 200) -> None:
                self._send(code, json.dumps(data).encode("utf-8"), "application/json")

            def _local(self) -> bool:
                # A page on another site that tricks the browser into calling us arrives with its own Host.
                return self.headers.get("Host", "") == f"127.0.0.1:{server.port}"

            def _authorised(self) -> bool:
                return self._local() and hmac.compare_digest(self.headers.get("X-Winston-Token", ""), server.token)

            def do_GET(self):
                if not self._local():
                    return self._send(403, b"", "text/plain")
                if self.path.startswith("/app/"):
                    given = self.path.split("/")[2] if self.path.count("/") >= 3 else ""
                    if not hmac.compare_digest(given, server.token):
                        return self._send(403, b"", "text/plain")
                    return self._send(200, UI_FILE.read_bytes(), "text/html; charset=utf-8")
                if not self._authorised():
                    return self._send(403, b"", "text/plain")
                if self.path == "/api/state":
                    return self._json(server.state())
                if self.path == "/api/focus":
                    return self._json({"n": server.focus_requests})
                self._send(404, b"", "text/plain")

            def do_POST(self):
                if not self._authorised():
                    return self._send(403, b"", "text/plain")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(length) or b"{}") if 0 <= length <= 65536 else None
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    return self._json({"ok": False, "message": "Bad request."}, 400)
                try:
                    if self.path == "/api/save":
                        return self._json(server.save(body))
                    if self.path == "/api/action":
                        return self._json(server.action(str(body.get("name", ""))))
                except Exception as exc:
                    print(f"[window] {self.path} failed: {exc!r}")
                    return self._json({"ok": False, "message": f"Something went wrong: {exc}"})
                self._send(404, b"", "text/plain")

        return Handler
