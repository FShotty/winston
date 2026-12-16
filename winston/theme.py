"""Colours and type shared by every Winston window."""
BG = "#0E0F13"
SIDEBAR = "#13151B"
CARD = "#1A1D25"
CARD_HOVER = "#222631"
BORDER = "#272B36"
TEXT = "#ECEEF2"
MUTED = "#8B93A3"
FAINT = "#5B6272"
ACCENT = "#6C8CFF"
ACCENT_HOVER = "#5877EE"
GOOD = "#34D399"
WARN = "#FBBF24"
DANGER = "#F87171"
KEY = "#000001"  # painted transparent, for rounded window corners

FONT = "Segoe UI"

STATE_COLORS = {
    "idle": FAINT, "listening": DANGER, "transcribing": WARN, "thinking": "#A78BFA",
    "speaking": GOOD, "handsfree": ACCENT, "error": DANGER,
}
