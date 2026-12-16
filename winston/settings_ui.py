"""The Winston window: settings, and how much Claude has been used."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
from dataclasses import asdict
from tkinter import messagebox, ttk

from . import usage
from .config import CONFIG_PATH, ROOT, Config

MODELS = {
    "Claude Opus 5.5 (default: capable)": "claude-opus-5-5",
    "Claude Sonnet 5.5 (faster, half the price)": "claude-sonnet-5-5",
    "Claude Haiku 5.5 (fastest, cheapest, least capable)": "claude-haiku-5-5",
    "Claude Fable 5.2 (most capable, twice the price)": "claude-fable-5-2",
}
FALLBACK_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_adam", "am_michael", "bf_emma", "bm_george"]

# (setting, label, kind, hint). kind: text / int / float / bool / or a list of choices
PAGES = {
    "Talking": [
        ("wake_word", "Name you call it", "text", "Say \"Hey <name>\" to start a conversation."),
        ("listen_on_start", "Listen for the name when Winston starts", "bool", ""),
        ("conversation_seconds", "Keep listening after a reply (seconds)", "int", "No name needed during this time. 0 = always need the name."),
        ("barge_in", "Pause when I talk over it", "bool", ""),
        ("barge_ratio", "How much louder than its voice I must be", "float", "Raise if it pauses by itself; lower if it never hears you cut in."),
        ("trail_off_seconds", "Wait for the rest of a half sentence (seconds)", "float", ""),
        ("voice_confirm", "Let me answer Allow/Deny by saying yes or no", "bool", ""),
    ],
    "Voice": [
        ("speak_replies", "Speak replies out loud", "bool", ""),
        ("tts_voice", "Voice", "voices", "Names starting af/bf are female, am/bm male; a = American, b = British."),
        ("tts_speed", "Speaking speed", "float", "1.0 is normal."),
        ("stt_model", "Speech recognition model", ["tiny.en", "base.en", "small.en", "medium.en", "large-v3-turbo"],
         "Bigger is more accurate and slower to load."),
    ],
    "Claude": [
        ("claude_model", "Model", "models", ""),
        ("claude_effort", "Thinking effort", ["low", "medium", "high"], "Lower is faster and cheaper."),
        ("claude_fast", "Fast mode (about twice the price)", "bool", "Only on Opus 5.5 and Fable 5.2."),
        ("confirm_shell", "Ask me before every PowerShell command", "bool", ""),
        ("auto_screenshot", "Send a screenshot after each set of actions", "bool", ""),
        ("max_steps", "Most steps for one request", "int", ""),
        ("workspace", "Folder for things it builds", "text", ""),
    ],
}


class SettingsWindow:
    """Open with SettingsWindow.show(app); only one exists at a time. Tk thread only."""

    _open: "SettingsWindow | None" = None

    @classmethod
    def show(cls, app) -> None:
        if cls._open is not None:
            cls._open.win.lift()
            cls._open.win.focus_force()
            cls._open._refresh_usage()
            return
        cls._open = cls(app)

    def __init__(self, app):
        self.app = app
        self.cfg: Config = app.cfg
        self.vars: dict[str, tuple[tk.Variable, str]] = {}
        self.win = win = tk.Toplevel(app.overlay.root)
        win.title(f"{app.name} - settings and usage")
        win.geometry("640x560")
        win.protocol("WM_DELETE_WINDOW", self._close)

        book = ttk.Notebook(win)
        book.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        book.add(self._usage_page(book), text="Usage")
        for title, rows in PAGES.items():
            book.add(self._settings_page(book, rows), text=title)
        book.add(self._app_page(book), text="App")

        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=10)
        self.status = ttk.Label(bar, text="Changes take effect after a restart.")
        self.status.pack(side="left")
        ttk.Button(bar, text="Save and restart", command=lambda: self._save(restart=True)).pack(side="right")
        ttk.Button(bar, text="Save", command=self._save).pack(side="right", padx=(0, 8))
        self._refresh_usage()

    # ---- pages ---------------------------------------------------------------

    def _usage_page(self, parent) -> ttk.Frame:
        page = ttk.Frame(parent, padding=14)
        self.now_label = ttk.Label(page, font=("Segoe UI", 11, "bold"), wraplength=580, justify="left")
        self.now_label.pack(anchor="w")
        self.key_label = ttk.Label(page, wraplength=580, justify="left")
        self.key_label.pack(anchor="w", pady=(2, 12))

        columns = ("calls", "input", "output", "cost")
        headings = {"calls": "Requests", "input": "Tokens in", "output": "Tokens out", "cost": "Estimated cost"}
        self.periods = ttk.Treeview(page, columns=columns, height=3)
        self.models = ttk.Treeview(page, columns=columns, height=5)
        for tree, first in ((self.periods, "Period"), (self.models, "Model (all time)")):
            tree.heading("#0", text=first)
            tree.column("#0", width=190, anchor="w")
            for column in columns:
                tree.heading(column, text=headings[column])
                tree.column(column, width=95, anchor="e")
        self.periods.pack(fill="x")
        ttk.Label(page, text="").pack()
        self.models.pack(fill="x")
        ttk.Label(page, wraplength=580, justify="left", foreground="#555", text=(
            "Costs are estimates from list prices and leave out web search fees. Your actual bill and "
            "remaining credit are in the Claude Console. Tokens in includes screenshots and the "
            "conversation so far, which is re-sent with every request.")).pack(anchor="w", pady=(12, 8))
        row = ttk.Frame(page)
        row.pack(anchor="w")
        ttk.Button(row, text="Refresh", command=self._refresh_usage).pack(side="left")
        ttk.Button(row, text="Open Claude Console billing",
                   command=lambda: os.startfile("https://platform.claude.com/settings/billing")).pack(side="left", padx=8)
        return page

    def _settings_page(self, parent, rows) -> ttk.Frame:
        page = ttk.Frame(parent, padding=14)
        page.columnconfigure(1, weight=1)
        line = 0
        for key, label, kind, hint in rows:
            value = getattr(self.cfg, key)
            if kind == "bool":
                var = tk.BooleanVar(value=bool(value))
                ttk.Checkbutton(page, text=label, variable=var).grid(row=line, column=0, columnspan=2, sticky="w", pady=3)
            else:
                ttk.Label(page, text=label).grid(row=line, column=0, sticky="w", pady=3, padx=(0, 12))
                if kind == "models":
                    shown = next((name for name, model in MODELS.items() if model == value), value)
                    var = tk.StringVar(value=shown)
                    ttk.Combobox(page, textvariable=var, values=list(MODELS), width=44).grid(row=line, column=1, sticky="w")
                elif kind == "voices" or isinstance(kind, list):
                    choices = self._voices() if kind == "voices" else kind
                    var = tk.StringVar(value=str(value))
                    ttk.Combobox(page, textvariable=var, values=choices, width=24).grid(row=line, column=1, sticky="w")
                else:
                    var = tk.StringVar(value=str(value))
                    ttk.Entry(page, textvariable=var, width=46 if kind == "text" else 10).grid(row=line, column=1, sticky="w")
            self.vars[key] = (var, kind if isinstance(kind, str) else "text")
            line += 1
            if hint:
                ttk.Label(page, text=hint, foreground="#666", wraplength=560, justify="left").grid(
                    row=line, column=0, columnspan=2, sticky="w", pady=(0, 6))
                line += 1
        return page

    def _app_page(self, parent) -> ttk.Frame:
        page = ttk.Frame(parent, padding=14)
        cfg = self.cfg
        ttk.Label(page, justify="left", text=(
            f"Talk to it:  hold {cfg.hotkey_assistant}\n"
            f"Dictate into any app:  hold {cfg.hotkey_dictate}\n"
            f"Read selected text aloud:  {cfg.hotkey_read_selection}\n"
            f"Microphone on/off:  {cfg.hotkey_listen}\n"
            f"New conversation:  {cfg.hotkey_new_chat}\n"
            "Stop everything:  Esc")).pack(anchor="w")
        ttk.Label(page, foreground="#666", text="Hotkeys can be changed by editing config.json.").pack(anchor="w", pady=(4, 14))
        for text, command in (
            ("Add Winston to the Start menu and desktop", self._make_shortcuts),
            ("Open the log", lambda: self._open_file(ROOT / "winston.log")),
            ("Open config.json", lambda: self._open_file(CONFIG_PATH)),
            ("Open the folder Winston builds in", lambda: os.startfile(self.app.workspace_path())),
            ("Start a new conversation", self.app._new_chat),
            ("Quit Winston", self.app.quit),
        ):
            ttk.Button(page, text=text, command=command, width=44).pack(anchor="w", pady=3)
        return page

    # ---- behaviour -----------------------------------------------------------

    def _voices(self) -> list[str]:
        try:
            voices = sorted(self.app.tts.kokoro.get_voices())
            english = [v for v in voices if v[:1] in "ab"]
            return english or voices
        except Exception:
            return FALLBACK_VOICES

    def _refresh_usage(self) -> None:
        cfg = self.cfg
        shown = next((name.split(" (")[0] for name, model in MODELS.items() if model == cfg.claude_model), cfg.claude_model)
        fast = ", fast mode" if cfg.claude_fast else ""
        self.now_label.configure(text=f"Using {shown} ({cfg.claude_model}), {cfg.claude_effort} effort{fast}")
        connected = "An API key is loaded." if os.environ.get("ANTHROPIC_API_KEY") else \
            "No API key found. Put one in the .env file and restart."
        hearing = getattr(self.app.stt, "device", "?")
        self.key_label.configure(text=f"{connected}  Speech recognition is running on: "
                                      f"{'graphics card' if hearing == 'cuda' else 'processor'}.")
        data = usage.summary()
        for tree, rows in ((self.periods, data["periods"]), (self.models, data["models"])):
            tree.delete(*tree.get_children())
            for name, row in rows.items():
                cost = f"${row['cost']:.2f}" + ("+" if row["unpriced"] else "")
                tree.insert("", "end", text=name, values=(f"{row['calls']:,}", f"{row['input']:,}", f"{row['output']:,}", cost))

    def collect(self) -> dict:
        """Read the form into {setting: value}. Raises ValueError naming the bad field."""
        values = {}
        for key, (var, kind) in self.vars.items():
            raw = var.get()
            try:
                if kind == "bool":
                    values[key] = bool(raw)
                elif kind == "int":
                    values[key] = int(str(raw).strip())
                elif kind == "float":
                    values[key] = float(str(raw).strip())
                elif kind == "models":
                    values[key] = MODELS.get(raw, str(raw).strip())
                else:
                    values[key] = str(raw).strip()
            except ValueError:
                raise ValueError(f"\"{raw}\" is not a valid number for {key}.") from None
            if values[key] == "" and key in ("wake_word", "claude_model", "tts_voice", "workspace"):
                raise ValueError(f"{key} can't be empty.")
        return values

    def _save(self, restart: bool = False) -> None:
        try:
            values = self.collect()
        except ValueError as exc:
            messagebox.showerror("Winston", str(exc), parent=self.win)
            return
        save_overrides(values)
        if restart:
            self.app.restart()
        else:
            self.status.configure(text="Saved. Restart Winston to apply.")

    def _make_shortcuts(self) -> None:
        try:
            made = make_shortcuts()
            messagebox.showinfo("Winston", "Shortcuts created:\n" + "\n".join(made), parent=self.win)
        except Exception as exc:
            messagebox.showerror("Winston", f"Couldn't create the shortcuts: {exc}", parent=self.win)

    def _open_file(self, path) -> None:
        if not path.exists():
            messagebox.showinfo("Winston", f"{path.name} doesn't exist yet.", parent=self.win)
            return
        subprocess.Popen(["notepad.exe", str(path)])

    def _close(self) -> None:
        type(self)._open = None
        self.win.destroy()


def save_overrides(values: dict) -> dict:
    """Merge the given settings into config.json, storing only what differs from the defaults."""
    defaults = asdict(Config())
    current = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    current.update(values)
    kept = {k: v for k, v in current.items() if k.startswith("_") or (k in defaults and v != defaults[k])}
    CONFIG_PATH.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    return kept


def make_shortcuts() -> list[str]:
    """Create Start menu and desktop shortcuts that start Winston without a console window."""
    from .tray import icon_image

    icon = ROOT / "winston.ico"
    icon_image(256).save(icon, format="ICO", sizes=[(256, 256), (48, 48), (32, 32), (16, 16)])
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    script = (
        "$w = New-Object -ComObject WScript.Shell; $made = @(); "
        "foreach ($folder in 'Programs','Desktop') { "
        "$path = Join-Path ([Environment]::GetFolderPath($folder)) 'Winston.lnk'; "
        "$s = $w.CreateShortcut($path); $s.TargetPath = $env:W_TARGET; $s.Arguments = '-m winston'; "
        "$s.WorkingDirectory = $env:W_ROOT; $s.IconLocation = $env:W_ICON; "
        "$s.Description = 'Winston voice assistant'; $s.Save(); $made += $path }; $made"
    )
    env = dict(os.environ, W_TARGET=pythonw, W_ROOT=str(ROOT), W_ICON=str(icon))
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                          capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip() or "PowerShell failed")
    return [line for line in done.stdout.splitlines() if line.strip()]
