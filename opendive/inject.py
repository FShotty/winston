"""Put text into the focused app, and read what is selected there."""
from __future__ import annotations

import time

import pyautogui
import pyperclip

pyautogui.PAUSE = 0.02


def type_text(text: str, press_enter: bool = False) -> None:
    """Paste text at the cursor of whatever app has focus, keeping the user's clipboard."""
    try:
        saved = pyperclip.paste()
    except Exception:
        saved = None
    pyperclip.copy(text)
    time.sleep(0.05)
    pyautogui.hotkey("ctrl", "v")
    if press_enter:
        time.sleep(0.05)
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
    marker = "⁣opendive⁣"
    pyperclip.copy(marker)
    pyautogui.hotkey("ctrl", "c")
    text = marker
    for _ in range(20):
        time.sleep(0.03)
        text = pyperclip.paste()
        if text != marker:
            break
    pyperclip.copy(saved)
    return "" if text == marker else text.strip()
