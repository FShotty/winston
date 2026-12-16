"""What the Winston window can change: the list of settings, checking them, and saving them."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict

from .config import CONFIG_PATH, ROOT, Config

MODELS = [
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "note": "Capable all-rounder. The default.", "price": "$4 in / $20 out"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "note": "Faster, about half the price.", "price": "$2 in / $10 out"},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "note": "Fastest and cheapest. Weakest at screen control.", "price": "$0.10 in / $0.50 out"},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2", "note": "Most capable. Twice the price of Opus.", "price": "$8 in / $40 out"},
]
FALLBACK_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_adam", "am_michael", "bf_emma", "bm_george"]


def _s(key, label, kind, hint="", **extra) -> dict:
    return {"key": key, "label": label, "kind": kind, "hint": hint, **extra}


# kind: text / int / float / bool / choice (few options) / select (many) / model
PAGES = [
    {"id": "conversation", "title": "Conversation", "subtitle": "How you and Winston take turns", "groups": [
        {"title": "Getting its attention", "rows": [
            _s("wake_word", "Name", "text", "Say \"Hey\" and this name to start a conversation."),
            _s("listen_on_start", "Listen for the name on startup", "bool", "When off, start it with the hotkey or the tray icon."),
            _s("conversation_seconds", "Stay listening after a reply", "int", "How long you can keep talking without the name. 0 always needs the name.",
               min=0, max=600, unit="seconds"),
        ]},
        {"title": "Interruptions", "rows": [
            _s("barge_in", "Pause when I talk over it", "bool", "Start speaking and it goes quiet to listen."),
            _s("barge_ratio", "Cut-in sensitivity", "float", "Raise if it pauses by itself. Lower if it doesn't hear you cut in.",
               min=1.1, max=5, step=0.1),
            _s("trail_off_seconds", "Wait for unfinished sentences", "float", "How long to wait when you stop on \"uh\" or \"and\".",
               min=0, max=15, step=0.5, unit="seconds"),
            _s("voice_confirm", "Answer Allow / Deny by voice", "bool", "Say yes or no instead of clicking."),
        ]},
    ]},
    {"id": "voice", "title": "Voice", "subtitle": "How Winston sounds and hears", "groups": [
        {"title": "Speaking", "rows": [
            _s("speak_replies", "Speak replies out loud", "bool"),
            _s("tts_voice", "Voice", "select", "af / bf are female, am / bm male. a is American, b is British.", choices="voices"),
            _s("tts_speed", "Speaking speed", "float", "1.0 is a normal pace.", min=0.5, max=2, step=0.05),
        ]},
        {"title": "Hearing", "rows": [
            _s("stt_model", "Speech recognition", "select", "Larger models are more accurate and slower to load.",
               choices=["tiny.en", "base.en", "small.en", "medium.en", "large-v3-turbo"]),
        ]},
    ]},
    {"id": "claude", "title": "Intelligence", "subtitle": "The Claude model doing the thinking", "groups": [
        {"title": "Model", "rows": [
            _s("claude_model", "Model", "model"),
            _s("claude_effort", "Thinking effort", "choice", "Lower is faster and cheaper.", choices=["low", "medium", "high"]),
            _s("claude_fast", "Fast mode", "bool", "Quicker replies at about twice the price. Opus 5.5 and Fable 5.2 only."),
        ]},
        {"title": "Behaviour", "rows": [
            _s("confirm_shell", "Ask before PowerShell commands", "bool", "Shows you each command to allow or deny."),
            _s("auto_screenshot", "Screenshot after each set of actions", "bool", "Saves a round trip on every step."),
            _s("max_steps", "Step limit per request", "int", "", min=1, max=200),
            _s("workspace", "Build folder", "text", "Where the things it makes for you are saved."),
        ]},
    ]},
]
_ROWS = {row["key"]: row for page in PAGES for group in page["groups"] for row in group["rows"]}


def voices(app) -> list[str]:
    try:
        found = sorted(app.tts.kokoro.get_voices())
        return [v for v in found if v[:1] in "ab"] or found
    except Exception:
        return FALLBACK_VOICES


def current(cfg: Config) -> dict:
    return {key: getattr(cfg, key) for key in _ROWS}


def validate(values: dict) -> dict:
    """Check and tidy settings sent by the window. Raises ValueError with a message for the user."""
    cleaned = {}
    for key, raw in values.items():
        row = _ROWS.get(key)
        if row is None:
            continue  # the window may only change what it shows
        kind, label = row["kind"], row["label"]
        if kind == "bool":
            if not isinstance(raw, bool):
                raise ValueError(f"\"{label}\" must be on or off.")
            value = raw
        elif kind in ("int", "float"):
            try:
                value = int(str(raw).strip()) if kind == "int" else float(str(raw).strip())
            except ValueError:
                raise ValueError(f"\"{label}\" needs a{' whole' if kind == 'int' else ''} number.") from None
            if value != value or not row.get("min", value) <= value <= row.get("max", value):  # also catches NaN
                raise ValueError(f"\"{label}\" must be between {row['min']} and {row['max']}.")
        else:
            value = str(raw).strip()
            if not value:
                raise ValueError(f"\"{label}\" can't be empty.")
            if len(value) > 300:
                raise ValueError(f"\"{label}\" is too long.")
            if isinstance(row.get("choices"), list) and value not in row["choices"]:
                raise ValueError(f"\"{value}\" isn't an option for \"{label}\".")
        cleaned[key] = value
    return cleaned


def save_overrides(values: dict) -> dict:
    """Merge the given settings into config.json, storing only what differs from the defaults."""
    defaults = asdict(Config())
    current_file = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    current_file.update(values)
    kept = {k: v for k, v in current_file.items() if k.startswith("_") or (k in defaults and v != defaults[k])}
    CONFIG_PATH.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    return kept


def make_shortcuts() -> list[str]:
    """Create Start menu and desktop shortcuts that start Winston without a console window."""
    from .tray import save_ico

    icon = ROOT / "winston.ico"
    save_ico(icon)
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    script = (
        "$w = New-Object -ComObject WScript.Shell; $made = @(); "
        "foreach ($folder in 'Programs','Desktop') { "
        "$path = Join-Path ([Environment]::GetFolderPath($folder)) 'Winston.lnk'; "
        "$s = $w.CreateShortcut($path); $s.TargetPath = $env:W_TARGET; $s.Arguments = '-m winston --window'; "
        "$s.WorkingDirectory = $env:W_ROOT; $s.IconLocation = $env:W_ICON; "
        "$s.Description = 'Winston voice assistant'; $s.Save(); $made += $path }; $made"
    )
    env = dict(os.environ, W_TARGET=pythonw, W_ROOT=str(ROOT), W_ICON=str(icon))
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                          capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip() or "PowerShell failed")
    return [line for line in done.stdout.splitlines() if line.strip()]
