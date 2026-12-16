"""Colours and type shared by the status pill, the Allow/Deny dialog and the icon.
The main window (winston/ui/index.html) uses the same palette in CSS."""
BG = "#0C0D10"
SIDEBAR = "#101116"
CARD = "#16181D"
CARD_HOVER = "#1E2027"
BORDER = "#2A2C33"
TEXT = "#EDEAE3"
MUTED = "#9A968C"
FAINT = "#646058"
ACCENT = "#D9B978"        # champagne gold
ACCENT_HOVER = "#C7A662"
ON_ACCENT = "#17130A"
GOOD = "#7FC8A0"
WARN = "#E5B567"
DANGER = "#E8857A"
KEY = "#000001"  # painted transparent, for rounded window corners

from .system import FONT, MONO_FONT  # noqa: E402,F401

STATE_COLORS = {
    "idle": FAINT, "listening": DANGER, "transcribing": WARN, "thinking": "#B7A6E8",
    "speaking": GOOD, "handsfree": ACCENT, "error": DANGER,
}
