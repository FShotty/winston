"""Put text into the focused app, and read what is selected there."""
from __future__ import annotations

import time

import pyautogui
import pyperclip

from . import system

pyautogui.PAUSE = 0.02

synthetic_until = 0.0  # until then, key presses are ours, not the user's (see hotkeys.py)


def mark_synthetic(seconds: float = 0.3) -> None:
    """Note that this app is about to press keys, so the hotkey listener can tell them from the user's.
    Windows flags injected keys itself; macOS doesn't, so there the listener goes by this."""
    global synthetic_until
    synthetic_until = max(synthetic_until, time.monotonic() + seconds)


def chord(*keys: str) -> None:
    """Press a key combination, e.g. chord("ctrl", "v")."""
    mark_synthetic()
    if not system.MAC:
        pyautogui.hotkey(*keys)
        return
    for key in keys:  # macOS drops the modifier when the keys arrive too close together
        pyautogui.keyDown(key)
        time.sleep(0.03)
    for key in reversed(keys):
        pyautogui.keyUp(key)
        time.sleep(0.01)


def type_text(text: str, press_enter: bool = False) -> None:
    """Paste text at the cursor of whatever app has focus, keeping the user's clipboard."""
    try:
        saved = pyperclip.paste()
    except Exception:
        saved = None
    pyperclip.copy(text)
    time.sleep(0.05)
    chord(*system.PASTE)
    if press_enter:
        time.sleep(0.05)
        mark_synthetic()
        pyautogui.press("enter")
    if saved is not None:
        time.sleep(0.3)  # let the paste land before the clipboard changes back
        pyperclip.copy(saved)


def selected_text() -> str:
    """Copy the current selection and return it, restoring the clipboard afterwards."""
    try:
        saved = pyperclip.paste()
    except Exception:
        saved = ""
    marker = "⁣winston⁣"
    pyperclip.copy(marker)
    chord(*system.COPY)
    text = marker
    for _ in range(20):
        time.sleep(0.03)
        text = pyperclip.paste()
        if text != marker:
            break
    pyperclip.copy(saved)
    return "" if text == marker else text.strip()
