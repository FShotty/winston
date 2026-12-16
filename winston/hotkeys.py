"""Global hotkeys: hold-to-talk on modifier combos, plus tap combos and Esc."""
from __future__ import annotations

import sys
import time
from typing import Callable

from pynput import keyboard

from . import inject

_MAC = sys.platform == "darwin"

_MODIFIERS = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl", "ctrl": "ctrl",
    "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt", "alt": "alt",
    "cmd": "win", "cmd_l": "win", "cmd_r": "win",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
}


# macOS identifies keys by position, not letter. Needed because holding Option changes what a key types.
_MAC_KEYS = {0: "a", 1: "s", 2: "d", 3: "f", 4: "h", 5: "g", 6: "z", 7: "x", 8: "c", 9: "v", 11: "b", 12: "q",
             13: "w", 14: "e", 15: "r", 16: "y", 17: "t", 18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5",
             25: "9", 26: "7", 28: "8", 29: "0", 31: "o", 32: "u", 34: "i", 35: "p", 37: "l", 38: "j", 40: "k",
             45: "n", 46: "m"}


def _name(key) -> str:
    if isinstance(key, keyboard.Key):
        return _MODIFIERS.get(key.name, key.name)
    vk = getattr(key, "vk", None)
    if _MAC:
        if vk in _MAC_KEYS:
            return _MAC_KEYS[vk]
    elif vk is not None and (48 <= vk <= 57 or 65 <= vk <= 90):
        return chr(vk).lower()  # stable even while Ctrl is held
    return (getattr(key, "char", None) or "").lower()


def _parse(combo: str) -> frozenset[str]:
    return frozenset(part.strip().lower() for part in combo.split("+") if part.strip())


class Hotkeys:
    """hold: {combo: (on_down, on_up, on_cancel)}   tap: {combo: callback}

    A hold starts when exactly its modifiers are down, ends when one is released,
    and is cancelled if any other key is pressed meanwhile (so Ctrl+Alt+R is a tap,
    not a recording). Callbacks run on the listener thread and must return fast.
    """

    MIN_HOLD = 0.25

    def __init__(self, hold: dict, tap: dict, on_escape: Callable[[], None]):
        self.hold = {_parse(k): v for k, v in hold.items()}
        self.tap = {_parse(k): v for k, v in tap.items()}
        self.on_escape = on_escape
        self.held: set[str] = set()
        self._active: frozenset[str] | None = None
        self._since = 0.0
        self._listener = keyboard.Listener(
            on_press=self._press, on_release=self._release, win32_event_filter=self._real_keys_only)

    @staticmethod
    def _real_keys_only(msg, data) -> bool:
        """Ignore keystrokes this app (or Claude) injects, so they can't trigger hotkeys or Esc."""
        return not (data.flags & 0x10)  # LLKHF_INJECTED

    def start(self) -> None:
        self._listener.start()

    def modifiers_down(self) -> bool:
        return bool(self.held)

    def _press(self, key) -> None:
        if _MAC and time.monotonic() < inject.synthetic_until:
            return  # a key this app (or Claude) is pressing, not the user: macOS can't flag those for us
        name = _name(key)
        if not name or name in self.held:
            return  # unknown key or auto-repeat
        if name == "esc":
            self._cancel()
            self.on_escape()
            return
        is_modifier = name in ("ctrl", "alt", "win", "shift")
        self.held.add(name)
        combo = frozenset(self.held)
        if self._active is not None and combo != self._active:
            self._cancel()
        if is_modifier:
            if combo in self.hold and self._active is None:
                self._active, self._since = combo, time.monotonic()
                self.hold[combo][0]()
        elif combo in self.tap:
            self.tap[combo]()

    def _release(self, key) -> None:
        name = _name(key)
        self.held.discard(name)
        if self._active is not None and name in self._active:
            combo, self._active = self._active, None
            if time.monotonic() - self._since >= self.MIN_HOLD:
                self.hold[combo][1]()
            else:
                self.hold[combo][2]()

    def _cancel(self) -> None:
        if self._active is not None:
            combo, self._active = self._active, None
            self.hold[combo][2]()
