"""Opens each piece of Winston's interface for a few seconds to prove it starts on this computer:
the status pill, the window, and (on a Mac) the menu bar icon. Needs a desktop session, but no
API key, microphone or speakers. Run: python tests/smoke_interface.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from winston import server as server_module  # noqa: E402
from winston import settings_ui, system, usage  # noqa: E402
from winston.config import Config  # noqa: E402

scratch = Path(tempfile.mkdtemp())
usage.LOG_PATH = scratch / "usage.jsonl"
settings_ui.CONFIG_PATH = scratch / "config.json"
failures = 0


def report(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name} {detail}".rstrip(), flush=True)


def fake_app(calls: list) -> NS:
    return NS(name="Winston", cfg=Config(), overlay=NS(state=("idle", "")), tts=None, stt=NS(device="cpu"),
              handsfree=NS(active=False), _in_session=lambda when: False, activity=deque(),
              jobs=NS(put=lambda job: calls.append("mic")), _toggle_listening=None,
              _new_chat=lambda: calls.append("new_chat"), stop_everything=lambda: calls.append("stop"),
              restart=lambda reopen_window=False: calls.append("restart"), quit=lambda: calls.append("quit"),
              open_settings=lambda: calls.append("show"), workspace_path=lambda: scratch)


def helper_follows_the_app(name: str, module: str, extra: list[str]) -> None:
    """Start a helper process against a stand-in app, then take the app away: the helper must stay up
    while the app is there and close by itself once it is gone."""
    srv = server_module.WindowServer(fake_app([]))
    process = subprocess.Popen([sys.executable, "-m", module, srv.url, srv.token, *extra], cwd=ROOT,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(8)
    alive = process.poll() is None
    srv.httpd.shutdown()
    srv.httpd.server_close()
    try:
        code = process.wait(timeout=25)
    except subprocess.TimeoutExpired:
        process.kill()
        code = "still running"
    output = (process.stdout.read() or "").strip()[-1500:]
    report(f"{name} stays open while the app runs", alive, "" if alive else f"(exited {code})\n{output}")
    report(f"{name} closes when the app quits", code == 0, "" if code == 0 else f"(exit {code})\n{output}")


print("status pill")
try:
    from winston.overlay import Overlay
    overlay = Overlay()
    overlay.set("thinking", "Interface check")
    overlay.root.after(1500, lambda: overlay.set("idle", ""))
    overlay.root.after(2500, overlay.root.destroy)
    overlay.run()
    report("the status pill shows and hides", True)
except Exception as exc:
    report("the status pill shows and hides", False, repr(exc))

print("window")
helper_follows_the_app("the window", "winston.window", [])

if system.MAC or "--tray" in sys.argv:
    print("menu bar icon")
    helper_follows_the_app("the menu bar icon", "winston.tray", ["Winston"])

print("all interface checks passed" if not failures else f"{failures} interface checks FAILED")
sys.exit(1 if failures else 0)
