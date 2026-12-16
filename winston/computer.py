"""Runs Claude's computer-use actions (screenshot, mouse, keyboard) on this computer.

Implements the members of the `computer_toolset_20260801` toolset. Claude works in
the pixel space of the screenshots we send, which are scaled down to fit the model's
image limits, so every coordinate is scaled back up to real screen pixels here.
"""
from __future__ import annotations

import base64
import io
import math
import time

import mss
import pyautogui
from PIL import Image

from . import inject, system

pyautogui.FAILSAFE = True  # slamming the mouse into a screen corner aborts the action

# Image limits for Claude 4.7+ models (see the vision docs): long edge and visual tokens.
_MAX_EDGE = 2576
_MAX_TOKENS = 4784

_KEYS = {
    "return": "enter", "escape": "esc", "backspace": "backspace",
    "control": "ctrl", "page_down": "pagedown", "page_up": "pageup",
    "next": "pagedown", "prior": "pageup", "del": "delete", "ins": "insert", "caps_lock": "capslock",
    "print": "printscreen", "minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".",
    "slash": "/", "backslash": "\\", "semicolon": ";", "apostrophe": "'", "grave": "`",
    "bracketleft": "[", "bracketright": "]",
    **system.OS_KEYS,  # the Windows key on a PC is Command on a Mac, and so on
}


def _fits(w: int, h: int, max_edge: int) -> bool:
    return (math.ceil(w / 28) * 28 <= max_edge and math.ceil(h / 28) * 28 <= max_edge
            and math.ceil(w / 28) * math.ceil(h / 28) <= _MAX_TOKENS)


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Largest size with the same aspect ratio that fits the image limits."""
    max_edge = min(max_edge, _MAX_EDGE)
    if _fits(width, height, max_edge):
        return width, height
    aspect = width / height
    lo, hi = 1, max(width, height)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        w, h = (mid, max(round(mid / aspect), 1)) if width >= height else (max(round(mid * aspect), 1), mid)
        if _fits(w, h, max_edge):
            lo = mid
        else:
            hi = mid
    return (lo, max(round(lo / aspect), 1)) if width >= height else (max(round(lo * aspect), 1), lo)


def _image_block(image: Image.Image, fmt: str = "jpeg") -> list[dict]:
    buffer = io.BytesIO()
    if fmt == "png":
        image.save(buffer, format="PNG", compress_level=3)
    else:
        image.save(buffer, format="JPEG", quality=85)
    data = base64.standard_b64encode(buffer.getvalue()).decode("ascii")
    media = "image/png" if fmt == "png" else "image/jpeg"
    return [{"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}]


def _key_name(name: str) -> str:
    key = name.strip()
    lowered = key.lower()
    mapped = _KEYS.get(lowered, lowered)
    if mapped.startswith("kp_"):
        mapped = "num" + mapped[3:]
    if mapped not in pyautogui.KEYBOARD_KEYS:
        raise ValueError(f"Unknown key: {name!r}")
    return mapped


def _combo(text: str) -> list[str]:
    if text == "+":
        return ["+"]
    return [_key_name(part) for part in text.split("+") if part]


class Computer:
    def __init__(self, max_edge: int = 1366, image_format: str = "jpeg"):
        self.max_edge = max_edge
        self.image_format = image_format
        with mss.mss() as grabber:
            monitor = grabber.monitors[1]  # primary display
        self.left, self.top = monitor["left"], monitor["top"]
        self.width, self.height = monitor["width"], monitor["height"]
        self.shot_w, self.shot_h = fit_size(self.width, self.height, max_edge)

    # ---- coordinates -----------------------------------------------------

    def _to_screen(self, coordinate) -> tuple[int, int]:
        x, y = coordinate
        x = min(max(float(x), 0), self.shot_w - 1)
        y = min(max(float(y), 0), self.shot_h - 1)
        return (self.left + round(x * self.width / self.shot_w),
                self.top + round(y * self.height / self.shot_h))

    def _grab(self) -> Image.Image:
        with mss.mss() as grabber:
            raw = grabber.grab({"left": self.left, "top": self.top, "width": self.width, "height": self.height})
        # On a Retina Mac this image has more pixels than the screen has points; the mouse works in points.
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    # ---- dispatch --------------------------------------------------------

    def run(self, name: str, args: dict):
        """Execute one member call. Returns a string or a list of content blocks; raises on failure."""
        handler = getattr(self, f"_do_{name}", None)
        if handler is None:
            raise ValueError(f"Unknown or unimplemented member: {name}")
        return handler(args)

    def describe(self, name: str, args: dict) -> str:
        """Short human-readable label for the status pill."""
        if name == "type":
            return f"Typing: {str(args.get('text', ''))[:40]}"
        if name in ("key", "hold_key"):
            return f"Pressing {args.get('text', '')}"
        if name == "screenshot" or name == "zoom":
            return "Looking at the screen"
        if name == "scroll":
            return f"Scrolling {args.get('scroll_direction', '')}"
        if name == "wait":
            return "Waiting"
        return name.replace("_", " ").capitalize()

    # ---- seeing ----------------------------------------------------------

    def _do_screenshot(self, args):
        image = self._grab()
        if image.size != (self.shot_w, self.shot_h):
            image = image.resize((self.shot_w, self.shot_h), Image.LANCZOS)
        return _image_block(image, self.image_format)

    def _do_zoom(self, args):
        x0, y0, x1, y1 = args["region"]
        left, top = self._to_screen((min(x0, x1), min(y0, y1)))
        right, bottom = self._to_screen((max(x0, x1), max(y0, y1)))
        if right - left < 2 or bottom - top < 2:
            raise ValueError("zoom region is empty")
        image = self._grab()
        sx, sy = image.width / self.width, image.height / self.height  # 2 on a Retina display, else 1
        crop = image.crop((round((left - self.left) * sx), round((top - self.top) * sy),
                           round((right - self.left) * sx), round((bottom - self.top) * sy)))
        # Scale to fit within the usual screenshot dimensions, keeping the aspect ratio.
        factor = min(self.shot_w / crop.width, self.shot_h / crop.height)
        size = (max(round(crop.width * factor), 1), max(round(crop.height * factor), 1))
        return _image_block(crop.resize(size, Image.LANCZOS), self.image_format)

    # ---- mouse -----------------------------------------------------------

    def _click(self, args, button: str = "left", clicks: int = 1):
        modifiers = _combo(args["text"]) if args.get("text") else []
        if modifiers:
            inject.mark_synthetic(1.0)
        if args.get("coordinate") is not None:
            pyautogui.moveTo(*self._to_screen(args["coordinate"]), duration=0.15)
        for key in modifiers:
            pyautogui.keyDown(key)
        try:
            pyautogui.click(button=button, clicks=clicks, interval=0.08)
        finally:
            for key in reversed(modifiers):
                pyautogui.keyUp(key)
        return "OK"

    def _do_left_click(self, args):
        return self._click(args)

    def _do_right_click(self, args):
        return self._click(args, button="right")

    def _do_middle_click(self, args):
        return self._click(args, button="middle")

    def _do_double_click(self, args):
        return self._click(args, clicks=2)

    def _do_triple_click(self, args):
        return self._click(args, clicks=3)

    def _do_left_click_drag(self, args):
        modifiers = _combo(args["text"]) if args.get("text") else []
        if modifiers:
            inject.mark_synthetic(1.0)
        pyautogui.moveTo(*self._to_screen(args["start_coordinate"]), duration=0.15)
        for key in modifiers:
            pyautogui.keyDown(key)
        try:
            pyautogui.mouseDown()
            pyautogui.moveTo(*self._to_screen(args["coordinate"]), duration=0.4)
            pyautogui.mouseUp()
        finally:
            for key in reversed(modifiers):
                pyautogui.keyUp(key)
        return "OK"

    def _do_mouse_move(self, args):
        pyautogui.moveTo(*self._to_screen(args["coordinate"]), duration=0.15)
        return "OK"

    def _do_left_mouse_down(self, args):
        pyautogui.mouseDown()
        return "OK"

    def _do_left_mouse_up(self, args):
        pyautogui.mouseUp()
        return "OK"

    def _do_cursor_position(self, args):
        x, y = pyautogui.position()
        return (f"X={round((x - self.left) * self.shot_w / self.width)}, "
                f"Y={round((y - self.top) * self.shot_h / self.height)}")

    def _do_scroll(self, args):
        if args.get("coordinate") is not None:
            pyautogui.moveTo(*self._to_screen(args["coordinate"]), duration=0.1)
        amount = max(1, int(args.get("scroll_amount", 3)))
        direction = args["scroll_direction"]
        modifiers = _combo(args["text"]) if args.get("text") else []
        if modifiers:
            inject.mark_synthetic(1.0)
        for key in modifiers:
            pyautogui.keyDown(key)
        try:
            for _ in range(amount):
                if direction == "up":
                    pyautogui.scroll(system.SCROLL_STEP)
                elif direction == "down":
                    pyautogui.scroll(-system.SCROLL_STEP)
                elif direction == "left":
                    pyautogui.hscroll(-system.SCROLL_STEP)
                elif direction == "right":
                    pyautogui.hscroll(system.SCROLL_STEP)
                else:
                    raise ValueError(f"Unknown scroll direction: {direction!r}")
                time.sleep(0.02)
        finally:
            for key in reversed(modifiers):
                pyautogui.keyUp(key)
        return "OK"

    # ---- keyboard --------------------------------------------------------

    def _do_type(self, args):
        inject.type_text(str(args["text"]))  # paste: fast, and correct for any character
        return "OK"

    def _do_key(self, args):
        keys = _combo(str(args["text"]))
        repeat = min(max(int(args.get("repeat", 1)), 1), 100)
        for _ in range(repeat):
            inject.chord(*keys)
        return "OK"

    def _do_hold_key(self, args):
        keys = _combo(str(args["text"]))
        duration = min(max(float(args["duration"]), 0), 30)
        inject.mark_synthetic(duration + 0.3)
        for key in keys:
            pyautogui.keyDown(key)
        try:
            time.sleep(duration)
        finally:
            for key in reversed(keys):
                pyautogui.keyUp(key)
        return "OK"

    def _do_wait(self, args):
        time.sleep(min(max(float(args["duration"]), 0), 30))
        return "OK"
