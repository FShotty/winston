"""The Winston window. Runs as its own small process: python -m winston.window <url> <token>

It shows the page served by winston/server.py in a native window (Edge WebView2 underneath),
comes to the front when the main app asks, and closes itself when the main app goes away.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request

from .config import ROOT


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"X-Winston-Token": token})
    with urllib.request.urlopen(request, timeout=1) as reply:
        return json.loads(reply.read())


def _set_icon(window) -> None:
    """Title bar and taskbar icon. Cosmetic, so any failure is ignored."""
    try:
        import ctypes
        from .tray import save_ico
        icon = ROOT / "winston.ico"
        if not icon.exists():
            save_ico(icon)
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        hwnd = window.native.Handle.ToInt64()
        for which, size in ((0, 16), (1, 32)):  # ICON_SMALL, ICON_BIG
            handle = user32.LoadImageW(None, str(icon), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if handle:
                user32.SendMessageW(hwnd, 0x80, which, handle)  # WM_SETICON
    except Exception:
        pass


def _watch(window, base: str, token: str) -> None:
    _set_icon(window)
    seen = None
    misses = 0
    while True:
        time.sleep(0.6)
        try:
            n = _get(base + "/api/focus", token)["n"]
            misses = 0
        except Exception:
            misses += 1
            if misses >= 3:  # Winston has quit or is restarting
                window.destroy()
                return
            continue
        if seen is not None and n != seen:
            try:
                window.restore()
                window.on_top = True
                window.on_top = False
            except Exception:
                pass
        seen = n


def main() -> int:
    if len(sys.argv) < 3:
        return 2
    url, token = sys.argv[1], sys.argv[2]
    if not url.startswith("http://127.0.0.1:"):
        return 2
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Winston.VoiceAssistant")
    except Exception:
        pass
    import webview

    window = webview.create_window("Winston", url, width=1080, height=720, min_size=(920, 600),
                                   background_color="#0C0D10")
    base = url.split("/app/")[0]
    webview.start(lambda: threading.Thread(target=_watch, args=(window, base, token), daemon=True).start())
    return 0


if __name__ == "__main__":
    sys.exit(main())
