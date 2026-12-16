"""A small always-on-top status pill at the bottom of the screen, and the Allow/Deny dialog."""
from __future__ import annotations

import queue
import tkinter as tk

import customtkinter as ctk

from . import system
from . import theme as t

ctk.set_appearance_mode("dark")


def _dress(win) -> None:
    """Dark title bar and the Winston icon, without hiding the window. Cosmetic: never fatal."""
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        from .config import ROOT
        from .tray import save_ico
        icon = ROOT / "winston.ico"
        if not icon.exists():
            save_ico(icon)
        win.iconbitmap(str(icon))
    except Exception:
        pass


class Overlay:
    """Create and run on the main thread; call set() from any thread."""

    def __init__(self):
        self._updates: queue.Queue[tuple[str, str]] = queue.Queue()
        self.root = tk.Tk()
        corner = t.KEY
        if system.WINDOWS:
            self.root.overrideredirect(True)
            self.root.configure(bg=t.KEY)
            try:
                self.root.attributes("-transparentcolor", t.KEY)  # rounded corners
            except tk.TclError:
                pass
        else:
            corner = t.CARD  # no see-through colour here, so the pill's corners are filled in
            self.root.configure(bg=t.CARD)
            try:  # macOS: a floating panel with no title bar that never takes the keyboard from your app
                if not system.MAC:
                    raise tk.TclError("not a Mac")
                self.root.tk.call("::tk::unsupported::MacWindowStyle", "style", self.root._w, "help", "noActivates")
            except tk.TclError:
                self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.96)
        except tk.TclError:
            pass
        pill = ctk.CTkFrame(self.root, fg_color=t.CARD, bg_color=corner, corner_radius=22 if system.WINDOWS else 0,
                            border_width=1, border_color=t.BORDER)
        pill.pack()
        self.dot = ctk.CTkLabel(pill, text="●", text_color=t.STATE_COLORS["idle"], width=16,
                                font=ctk.CTkFont(family=t.FONT, size=13))
        self.dot.pack(side="left", padx=(18, 0), pady=10)
        self.label = ctk.CTkLabel(pill, text="", text_color=t.TEXT, wraplength=640, justify="left",
                                  font=ctk.CTkFont(family=t.FONT, size=14))
        self.label.pack(side="left", padx=(8, 20), pady=10)
        self._hide_job = None
        self._finish_dialog = None
        self.state = ("idle", "")
        self.voice_hint = False  # the app turns this on when spoken yes/no is available
        self.root.withdraw()
        self.root.after(50, self._drain)

    def set(self, state: str, text: str = "") -> None:
        self.state = (state, text)  # read by the window to show what Winston is doing
        self._updates.put((state, text))

    def ask(self, title: str, detail: str = "", timeout: float = 60) -> bool:
        """Show an Allow/Deny dialog and block the calling (non-UI) thread for the answer.
        No answer within the timeout counts as Deny."""
        answer: queue.Queue[bool] = queue.Queue()
        self.root.after(0, lambda: self._dialog(title, detail, answer, timeout))
        try:
            return answer.get(timeout=timeout + 5)
        except queue.Empty:
            return False

    def answer(self, value: bool) -> None:
        """Answer the open Allow/Deny dialog from another thread (used for spoken yes/no)."""
        self.root.after(0, lambda: self._finish_dialog and self._finish_dialog(value))

    def _dialog(self, title: str, detail: str, answer: queue.Queue, timeout: float) -> None:
        win = tk.Toplevel(self.root, bg=t.BG)
        win.withdraw()  # build it hidden, show it finished
        win.title("Winston needs your OK")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        body = ctk.CTkFrame(win, fg_color=t.BG, bg_color=t.BG)
        body.pack(padx=24, pady=22)
        ctk.CTkLabel(body, text="WINSTON WANTS TO", text_color=t.MUTED,
                     font=ctk.CTkFont(family=t.FONT, size=11, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(body, text=title, text_color=t.TEXT, wraplength=520, justify="left",
                     font=ctk.CTkFont(family=t.FONT, size=17, weight="bold")).pack(anchor="w", pady=(2, 0))
        if detail:
            lines = min(8, detail.count("\n") + 1 + len(detail) // 64)
            box = ctk.CTkTextbox(body, width=540, height=24 + 20 * lines, wrap="word", fg_color=t.CARD,
                                 text_color=t.TEXT, border_width=1, border_color=t.BORDER, corner_radius=12,
                                 font=ctk.CTkFont(family=t.MONO_FONT, size=13))
            box.insert("1.0", detail)
            box.configure(state="disabled")
            box.pack(pady=(14, 0))
        done = {"answered": False}

        def finish(value: bool) -> None:
            if not done["answered"]:
                done["answered"] = True
                self._finish_dialog = None
                answer.put(value)
                win.destroy()

        self._finish_dialog = finish
        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.pack(fill="x", pady=(18, 0))
        ctk.CTkLabel(buttons, text="Or say yes or no" if self.voice_hint else "", text_color=t.FAINT,
                     font=ctk.CTkFont(family=t.FONT, size=12)).pack(side="left")
        ctk.CTkButton(buttons, text="Allow", width=110, height=38, corner_radius=10, fg_color=t.ACCENT,
                      hover_color=t.ACCENT_HOVER, text_color=t.ON_ACCENT,
                      font=ctk.CTkFont(family=t.FONT, size=14, weight="bold"),
                      command=lambda: finish(True)).pack(side="right")
        ctk.CTkButton(buttons, text="Deny", width=110, height=38, corner_radius=10, fg_color="transparent",
                      hover_color=t.CARD, border_width=1, border_color=t.BORDER, text_color=t.TEXT,
                      font=ctk.CTkFont(family=t.FONT, size=14),
                      command=lambda: finish(False)).pack(side="right", padx=10)
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        win.after(int(timeout * 1000), lambda: finish(False))
        win.update_idletasks()
        x = (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2
        y = (win.winfo_screenheight() - win.winfo_reqheight()) // 3
        win.geometry(f"+{x}+{y}")
        _dress(win)
        win.deiconify()
        win.lift()

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        self.root.after(0, self.root.destroy)

    def _drain(self) -> None:
        latest = None
        while not self._updates.empty():
            latest = self._updates.get_nowait()
        if latest:
            self._show(*latest)
        self.root.after(50, self._drain)

    def _show(self, state: str, text: str) -> None:
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
            self._hide_job = None
        self.dot.configure(text_color=t.STATE_COLORS.get(state, t.STATE_COLORS["idle"]))
        self.label.configure(text=text or state.capitalize())
        self.root.deiconify()
        if not system.WINDOWS:
            self.root.lift()
        self.root.update_idletasks()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - width) // 2
        y = self.root.winfo_screenheight() - height - 90
        self.root.geometry(f"+{x}+{y}")
        if state == "idle":
            self._hide_job = self.root.after(2500 if text else 0, self.root.withdraw)
