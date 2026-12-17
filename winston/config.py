"""Settings. Defaults live here; config.json in the project root overrides them."""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
CONFIG_PATH = ROOT / "config.json"


@dataclass
class Config:
    # Hotkeys. Hold-keys are modifier-only so they never type anything.
    hotkey_dictate: str = "ctrl+win"        # hold: speak, release: text is typed into the focused app. On a Mac, win is Cmd and alt is Option
    hotkey_assistant: str = "ctrl+alt"      # hold: speak to the assistant
    hotkey_read_selection: str = "ctrl+alt+r"  # read the selected text aloud
    hotkey_listen: str = "ctrl+alt+h"       # turn the always-listening microphone on or off
    hotkey_new_chat: str = "ctrl+alt+n"      # forget the conversation and start over
    hotkey_settings: str = "ctrl+alt+s"      # open the settings and usage window
    # Esc always stops speech, cancels a recording, and stops Claude mid-task.

    # Speech to text (faster-whisper)
    stt_model: str = "small.en"             # tiny.en / base.en / small.en / medium.en / large-v3-turbo
    stt_device: str = "auto"                # auto / cpu / cuda
    stt_language: str = "en"

    # Text to speech (Kokoro)
    tts_voice: str = "af_heart"
    tts_speed: float = 1.1
    speak_replies: bool = True

    # Wake word: say "Hey <name>, ..." with no key press. Audio is transcribed on this PC;
    # only what you say after the name is sent to Claude.
    wake_word: str = "Winston"              # also the assistant's name
    listen_on_start: bool = True            # start with the microphone listening for the wake word
    silence_ms: int = 1000                  # pause that ends an utterance
    conversation_seconds: int = 45          # after a reply, keep listening this long without needing the name
    trail_off_seconds: float = 3.0          # if you stop on "uh" / "and" / "the", wait this long for the rest
    voice_confirm: bool = True              # answer Allow/Deny questions by saying "yes" or "no"
    barge_in: bool = True                   # start talking and Winston pauses to listen
    quiet_when_cut_off: bool = True         # once you talk over her, she stays quiet (no picking up where she left off)
    barge_ratio: float = 1.6                # how much louder than Winston's own voice you must be to cut in
    quiet_during_media: bool = True         # once a video or song Winston started is playing, stop talking and
                                            # close the conversation, so the video isn't heard as you talking

    # Dictation
    dictate_trailing_space: bool = True

    # Claude
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"              # low / medium / high: lower is faster and cheaper
    claude_fast: bool = False               # fast mode: quicker replies at about twice the price
    workspace: str = "~/WinstonProjects"   # where Claude builds things
    confirm_shell: bool = True              # ask before every PowerShell (on a Mac: shell) command
    screenshot_max_edge: int = 1366         # screenshots are scaled to this width before sending
    screenshot_format: str = "jpeg"         # jpeg uploads much faster; png is sharper
    auto_screenshot: bool = True            # send Claude a fresh screenshot after its actions, saving a round trip
    max_steps: int = 40                     # tool rounds allowed for one spoken request
    conversation_idle_minutes: int = 15     # after this long without talking, start a fresh conversation

    input_device: int | None = None        # None = the system's default microphone
    output_device: int | None = None


def load() -> Config:
    cfg = Config()
    if CONFIG_PATH.exists():
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Config)}
        for key, value in data.items():
            if key in known:
                setattr(cfg, key, value)
            elif not key.startswith("_"):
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
    """config.json holds only what you change, so improved defaults reach you on update."""
    if not CONFIG_PATH.exists():
        note = {"_help": "Add settings here to override the defaults listed in winston/config.py, "
                         "for example \"claude_effort\": \"medium\"."}
        CONFIG_PATH.write_text(json.dumps(note, indent=2), encoding="utf-8")
