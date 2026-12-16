"""The icon by the clock: open the window, mute the microphone, quit. Also draws the logo."""
from __future__ import annotations

from PIL import Image, ImageDraw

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
