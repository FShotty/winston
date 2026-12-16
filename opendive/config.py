"""Settings. Defaults live here; config.json in the project root overrides them."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
CONFIG_PATH = ROOT / "config.json"


@dataclass
class Config:
    # Hotkeys. Hold-keys are modifier-only so they never type anything.
    hotkey_dictate: str = "ctrl+win"        # hold: speak, release: text is typed into the focused app
    hotkey_assistant: str = "ctrl+alt"      # hold: speak to the assistant
    hotkey_read_selection: str = "ctrl+alt+r"  # read the selected text aloud
    hotkey_handsfree: str = "ctrl+alt+h"    # toggle open-mic conversation mode
    hotkey_new_chat: str = "ctrl+alt+n"      # forget the conversation and start over
    # Esc always stops speech, cancels a recording, and stops Claude mid-task.

    # Speech to text (faster-whisper)
    stt_model: str = "small.en"             # tiny.en / base.en / small.en / medium.en / large-v3-turbo
    stt_device: str = "auto"                # auto / cpu / cuda
    stt_language: str = "en"

    # Text to speech (Kokoro)
    tts_voice: str = "af_heart"
    tts_speed: float = 1.1
    speak_replies: bool = True

    # Hands-free mode
    handsfree_target: str = "assistant"     # assistant / dictate
    handsfree_silence_ms: int = 800         # pause that ends an utterance
    handsfree_send_enter: bool = False      # dictate target: press Enter after each utterance

    # Dictation
    dictate_trailing_space: bool = True

    # Claude
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"           # low / medium / high: lower is faster and cheaper
    workspace: str = "~/OpendiveProjects"   # where Claude builds things
    confirm_shell: bool = True              # ask before every PowerShell command
    screenshot_max_edge: int = 1600         # screenshots are scaled to this width before sending
    max_steps: int = 40                     # tool rounds allowed for one spoken request
    conversation_idle_minutes: int = 15     # after this long without talking, start a fresh conversation

    input_device: int | None = None        # None = Windows default microphone
    output_device: int | None = None


def load() -> Config:
    cfg = Config()
    if CONFIG_PATH.exists():
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Config)}
        for key, value in data.items():
            if key in known:
                setattr(cfg, key, value)
            else:
                print(f"[config] ignoring unknown setting: {key}")
    return cfg


def load_env() -> None:
    """Read KEY=value lines from .env in the project root into the environment (existing values win)."""
    import os

    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def write_default() -> None:
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(asdict(Config()), indent=2), encoding="utf-8")
