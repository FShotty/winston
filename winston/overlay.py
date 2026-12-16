"""A small always-on-top status pill at the bottom of the screen."""
from __future__ import annotations

import queue
import tkinter as tk

_COLORS = {
    "idle": "#6b7280", "listening": "#ef4444", "transcribing": "#f59e0b",
    "thinking": "#8b5cf6", "speaking": "#10b981", "handsfree": "#3b82f6",
    "error": "#ef4444",
}


class Overlay:
    """Create and run on the main thread; call set() from any thread."""

    def __init__(self):
        self._updates: queue.Queue[tuple[str, str]] = queue.Queue()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.92)
        self.root.configure(bg="#111827")
        frame = tk.Frame(self.root, bg="#111827", padx=14, pady=8)
        frame.pack()
        self.dot = tk.Label(frame, text="●", fg=_COLORS["idle"], bg="#111827", font=("Segoe UI", 12))
        self.dot.pack(side="left")
        self.label = tk.Label(frame, text="", fg="#f9fafb", bg="#111827", font=("Segoe UI", 10),
                              wraplength=640, justify="left")
        self.label.pack(side="left", padx=(8, 0))
        self._hide_job = None
        self._finish_dialog = None
        self.root.withdraw()
        self.root.after(50, self._drain)

    def set(self, state: str, text: str = "") -> None:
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
        win = tk.Toplevel(self.root)
        win.title("Winston needs your OK")
        win.attributes("-topmost", True)
        win.configure(bg="#111827", padx=18, pady=14)
        win.resizable(False, False)
        tk.Label(win, text=title, fg="#f9fafb", bg="#111827", font=("Segoe UI", 11, "bold"),
                 wraplength=520, justify="left").pack(anchor="w")
        if detail:
            box = tk.Text(win, height=min(8, detail.count("\n") + 1 + len(detail) // 70), width=70, wrap="word",
                          bg="#1f2937", fg="#e5e7eb", font=("Consolas", 10), relief="flat", padx=8, pady=6)
            box.insert("1.0", detail)
            box.configure(state="disabled")
            box.pack(pady=(10, 0))
        done = {"answered": False}

        def finish(value: bool) -> None:
            if not done["answered"]:
                done["answered"] = True
                self._finish_dialog = None
                answer.put(value)
                win.destroy()

        self._finish_dialog = finish
        buttons = tk.Frame(win, bg="#111827")
        buttons.pack(anchor="e", pady=(14, 0))
        tk.Button(buttons, text="Deny", width=10, command=lambda: finish(False)).pack(side="left", padx=(0, 8))
        tk.Button(buttons, text="Allow", width=10, command=lambda: finish(True)).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        win.after(int(timeout * 1000), lambda: finish(False))
        win.update_idletasks()
        x = (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2
        y = (win.winfo_screenheight() - win.winfo_reqheight()) // 3
        win.geometry(f"+{x}+{y}")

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
        self.dot.configure(fg=_COLORS.get(state, _COLORS["idle"]))
        self.label.configure(text=text or state.capitalize())
        self.root.deiconify()
        self.root.update_idletasks()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - width) // 2
        y = self.root.winfo_screenheight() - height - 90
        self.root.geometry(f"+{x}+{y}")
        if state == "idle":
            self._hide_job = self.root.after(2500 if text else 0, self.root.withdraw)
