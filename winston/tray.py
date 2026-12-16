"""The icon by the clock: open the window, mute the microphone, quit."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont


def icon_image(size: int = 64) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((1, 1, size - 2, size - 2), fill="#111827", outline="#3b82f6", width=max(2, size // 16))
    try:
        font = ImageFont.truetype("segoeuib.ttf", int(size * 0.56))
    except OSError:
        font = ImageFont.load_default()
    draw.text((size / 2, size / 2), "W", fill="#f9fafb", font=font, anchor="mm")
    return image


def start(app):
    """Show the tray icon. Menu actions are handed to the app, which runs UI work on the Tk thread."""
    import pystray

    menu = pystray.Menu(
        pystray.MenuItem("Settings and usage", lambda: app.open_settings(), default=True),
        pystray.MenuItem("Microphone listening", lambda: app.jobs.put(app._toggle_listening),
                         checked=lambda item: app.handsfree.active),
        pystray.MenuItem("New conversation", lambda: app._new_chat()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(f"Quit {app.name}", lambda: app.quit()),
    )
    icon = pystray.Icon("winston", icon_image(64), f"{app.name} voice assistant", menu)
    icon.run_detached()
    return icon
