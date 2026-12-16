"""The icon by the clock (the menu bar on a Mac): open the window, mute the microphone, quit.
Also draws the logo.

On Windows the icon lives inside the main app. macOS wants every piece of interface on a
process's main thread, which the status pill already occupies, so there the icon runs as its
own small process (python -m winston.tray <url> <token> <name>) and talks to the app through
the same local, token-protected server the window uses.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.request

from PIL import Image, ImageDraw

from . import system
from . import theme as t

# The Winston mark: a butler's bow tie. Points are fractions of the icon's size; the same
# shape is drawn as SVG in winston/ui/index.html.
_LEFT_WING = [(0.17, 0.33), (0.47, 0.45), (0.47, 0.55), (0.17, 0.67)]
_KNOT = (0.43, 0.41, 0.57, 0.59)


def icon_image(size: int = 64) -> Image.Image:
    scale = 4  # draw large, shrink for smooth edges
    s = size * scale
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.24), fill="#15161B",
                           outline="#3A3424", width=max(1, s // 48))
    left = [(x * s, y * s) for x, y in _LEFT_WING]
    right = [((1 - x) * s, y * s) for x, y in _LEFT_WING]
    draw.polygon(left, fill=t.ACCENT)
    draw.polygon(right, fill=t.ACCENT)
    x0, y0, x1, y1 = _KNOT
    draw.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s), radius=int(s * 0.035), fill="#F0D9A6")
    return image.resize((size, size), Image.LANCZOS)


def save_ico(path) -> None:
    icon_image(256).save(path, format="ICO", sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])


def start(app):
    """Show the tray icon. Menu actions are handed to the app, which runs UI work on its own threads."""
    if system.MAC:
        return _Helper(app)
    import pystray

    menu = pystray.Menu(
        pystray.MenuItem(f"Open {app.name}", lambda: app.open_settings(), default=True),
        pystray.MenuItem("Microphone listening", lambda: app.jobs.put(app._toggle_listening),
                         checked=lambda item: app.handsfree.active),
        pystray.MenuItem("New conversation", lambda: app._new_chat()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(f"Quit {app.name}", lambda: app.quit()),
    )
    icon = pystray.Icon("winston", icon_image(64), f"{app.name} voice assistant", menu)
    icon.run_detached()
    return icon


class _Helper:
    """The icon in its own process. stop() takes it down."""

    def __init__(self, app):
        from .config import ROOT
        server = app.window_server()
        self.process = subprocess.Popen([sys.executable, "-m", "winston.tray", server.url, server.token, app.name],
                                        cwd=ROOT, creationflags=system.NO_WINDOW)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()


def _call(base: str, token: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data,
                                     headers={"X-Winston-Token": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=2) as reply:
        return json.loads(reply.read())


def main() -> int:
    if len(sys.argv) < 4:
        return 2
    url, token, name = sys.argv[1], sys.argv[2], sys.argv[3][:40]
    if not url.startswith("http://127.0.0.1:"):
        return 2
    base = url.split("/app/")[0]
    import pystray

    try:  # no Dock icon for this helper, just the one in the menu bar
        import AppKit
        AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    except Exception:
        pass

    def act(action: str):
        def run(*_):
            try:
                _call(base, token, "/api/action", {"name": action})
            except Exception as exc:
                print(f"[tray] {action} failed: {exc!r}")
        return run

    menu = pystray.Menu(
        pystray.MenuItem(f"Open {name}", act("show"), default=True),
        pystray.MenuItem("Microphone on / off", act("mic")),
        pystray.MenuItem("New conversation", act("new_chat")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(f"Quit {name}", act("quit")),
    )
    icon = pystray.Icon("winston", icon_image(64), f"{name} voice assistant", menu)

    def watch() -> None:
        misses = 0
        while misses < 3:  # the app has quit or is restarting: go with it
            time.sleep(1.5)
            try:
                _call(base, token, "/api/focus")
                misses = 0
            except Exception:
                misses += 1
        icon.stop()

    threading.Thread(target=watch, daemon=True).start()
    icon.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
