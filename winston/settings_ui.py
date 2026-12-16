"""The Winston window: usage at a glance, and the settings."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
from dataclasses import asdict
from tkinter import messagebox

import customtkinter as ctk

from . import theme as t
from . import usage
from .config import CONFIG_PATH, ROOT, Config

ctk.set_appearance_mode("dark")

MODELS = {
    "Claude Opus 5.5": "claude-opus-5-5",
    "Claude Sonnet 5.5": "claude-sonnet-5-5",
    "Claude Haiku 5.5": "claude-haiku-5-5",
    "Claude Fable 5.2": "claude-fable-5-2",
}
MODEL_NOTES = {
    "claude-opus-5-5": "Capable all-rounder. The default.",
    "claude-sonnet-5-5": "Faster, about half the price.",
    "claude-haiku-5-5": "Fastest and cheapest, least capable at screen control.",
    "claude-fable-5-2": "Most capable, about twice the price of Opus.",
}
FALLBACK_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_adam", "am_michael", "bf_emma", "bm_george"]

# (setting, label, kind, hint). kind: text / int / float / bool / models / voices / or a list of choices
PAGES = {
    "Talking": ("How you and Winston take turns", [
        ("wake_word", "Name", "text", "Say \"Hey\" and this name to start a conversation."),
        ("listen_on_start", "Listen for the name on startup", "bool", "Off means you start it with the hotkey or tray icon."),
        ("conversation_seconds", "Stay listening after a reply", "int", "Seconds you can keep talking without the name. 0 always needs the name."),
        ("barge_in", "Pause when I talk over it", "bool", "Start speaking and it goes quiet to listen."),
        ("barge_ratio", "Cut-in sensitivity", "float", "Raise if it pauses by itself. Lower if it doesn't hear you cut in."),
        ("trail_off_seconds", "Wait for unfinished sentences", "float", "Seconds to wait when you stop on \"uh\" or \"and\"."),
        ("voice_confirm", "Answer Allow / Deny by voice", "bool", "Say yes or no instead of clicking."),
    ]),
    "Voice": ("How Winston sounds and hears", [
        ("speak_replies", "Speak replies out loud", "bool", ""),
        ("tts_voice", "Voice", "voices", "af / bf are female, am / bm male. a is American, b is British."),
        ("tts_speed", "Speaking speed", "float", "1.0 is normal pace."),
        ("stt_model", "Speech recognition", ["tiny.en", "base.en", "small.en", "medium.en", "large-v3-turbo"],
         "Larger models are more accurate and slower to load."),
    ]),
    "Claude": ("The model doing the thinking", [
        ("claude_model", "Model", "models", ""),
        ("claude_effort", "Thinking effort", ["low", "medium", "high"], "Lower is faster and cheaper."),
        ("claude_fast", "Fast mode", "bool", "Quicker replies at about twice the price. Opus 5.5 and Fable 5.2 only."),
        ("confirm_shell", "Ask before PowerShell commands", "bool", "Shows you each command to allow or deny."),
        ("auto_screenshot", "Screenshot after each set of actions", "bool", "Saves a round trip per step."),
        ("max_steps", "Step limit per request", "int", ""),
        ("workspace", "Build folder", "text", "Where the things it makes for you are saved."),
    ]),
}
NAV = ["Usage", *PAGES, "App"]


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=t.FONT, size=size, weight=weight)


def compact(n: int) -> str:
    """1234 -> 1.2k, 3400000 -> 3.4M"""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1000:.0f}k"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def card(parent, **kw) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=t.CARD, corner_radius=14, border_width=1, border_color=t.BORDER, **kw)


class SettingsWindow:
    """Open with SettingsWindow.show(app); only one exists at a time. Tk thread only."""

    _open: "SettingsWindow | None" = None

    @classmethod
    def show(cls, app) -> None:
        if cls._open is not None:
            cls._open.win.deiconify()
            cls._open.win.lift()
            cls._open.win.focus_force()
            cls._open._refresh_usage()
            return
        cls._open = cls(app)

    def __init__(self, app):
        self.app = app
        self.cfg: Config = app.cfg
        self.vars: dict[str, tuple[tk.Variable, str]] = {}
        self.pages: dict[str, ctk.CTkBaseClass] = {}
        self.nav_buttons: dict[str, ctk.CTkButton] = {}

        self.win = win = ctk.CTkToplevel(app.overlay.root, fg_color=t.BG)
        win.title(app.name)
        win.geometry("940x640")
        win.minsize(860, 560)
        win.protocol("WM_DELETE_WINDOW", self._close)
        win.grid_columnconfigure(1, weight=1)
        win.grid_rowconfigure(0, weight=1)
        self._set_icon()

        self._build_sidebar()
        self.body = ctk.CTkFrame(win, fg_color=t.BG, corner_radius=0)
        self.body.grid(row=0, column=1, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)
        self.pages["Usage"] = self._usage_page()
        for name, (subtitle, rows) in PAGES.items():
            self.pages[name] = self._settings_page(name, subtitle, rows)
        self.pages["App"] = self._app_page()
        self._build_footer()
        self.show_page("Usage")
        self._refresh_usage()
        win.after(250, win.lift)

    # ---- frame -----------------------------------------------------------------

    def _set_icon(self) -> None:
        set_window_icon(self.win)

    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(self.win, fg_color=t.SIDEBAR, corner_radius=0, width=210)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(8, weight=1)

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="w", padx=20, pady=(24, 22))
        badge = ctk.CTkFrame(brand, width=36, height=36, corner_radius=18, fg_color=t.ACCENT)
        badge.pack(side="left")
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="W", text_color="#0B0D12", font=font(17, "bold")).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(brand, text=self.app.name, text_color=t.TEXT, font=font(18, "bold")).pack(side="left", padx=10)

        for row, name in enumerate(NAV, start=1):
            button = ctk.CTkButton(
                side, text=name, anchor="w", height=38, corner_radius=10, font=font(14),
                fg_color="transparent", hover_color=t.CARD, text_color=t.MUTED,
                command=lambda n=name: self.show_page(n))
            button.grid(row=row, column=0, sticky="ew", padx=12, pady=2)
            self.nav_buttons[name] = button

        status = ctk.CTkFrame(side, fg_color="transparent")
        status.grid(row=9, column=0, sticky="ew", padx=20, pady=(0, 20))
        self.mic_dot = ctk.CTkLabel(status, text="●", font=font(12), text_color=t.GOOD, width=14)
        self.mic_dot.pack(side="left")
        self.mic_label = ctk.CTkLabel(status, text="", text_color=t.MUTED, font=font(12))
        self.mic_label.pack(side="left", padx=6)

    def _build_footer(self) -> None:
        self.footer = bar = ctk.CTkFrame(self.body, fg_color=t.BG, corner_radius=0, height=64)
        bar.grid(row=1, column=0, sticky="ew")
        ctk.CTkFrame(bar, fg_color=t.BORDER, height=1, corner_radius=0).pack(fill="x")
        inner = ctk.CTkFrame(bar, fg_color="transparent")
        inner.pack(fill="x", padx=28, pady=14)
        self.status = ctk.CTkLabel(inner, text="Changes apply after a restart.", text_color=t.MUTED, font=font(12))
        self.status.pack(side="left")
        ctk.CTkButton(inner, text="Save and restart", height=36, corner_radius=10, font=font(13, "bold"),
                      fg_color=t.ACCENT, hover_color=t.ACCENT_HOVER, text_color="#0B0D12",
                      command=lambda: self._save(restart=True)).pack(side="right")
        ctk.CTkButton(inner, text="Save", height=36, width=80, corner_radius=10, font=font(13),
                      fg_color="transparent", hover_color=t.CARD, border_width=1, border_color=t.BORDER,
                      text_color=t.TEXT, command=self._save).pack(side="right", padx=10)

    def _page(self, title: str, subtitle: str) -> ctk.CTkScrollableFrame:
        page = ctk.CTkScrollableFrame(self.body, fg_color=t.BG, corner_radius=0,
                                      scrollbar_button_color=t.BORDER, scrollbar_button_hover_color=t.FAINT)
        page.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(page, text=title, text_color=t.TEXT, font=font(26, "bold"), anchor="w").grid(
            row=0, column=0, sticky="w", padx=28, pady=(26, 0))
        ctk.CTkLabel(page, text=subtitle, text_color=t.MUTED, font=font(13), anchor="w").grid(
            row=1, column=0, sticky="w", padx=28, pady=(0, 18))
        return page

    def show_page(self, name: str) -> None:
        for other, page in self.pages.items():
            page.grid_forget()
        self.pages[name].grid(row=0, column=0, sticky="nsew")
        for other, button in self.nav_buttons.items():
            selected = other == name
            button.configure(fg_color=t.CARD if selected else "transparent",
                             text_color=t.TEXT if selected else t.MUTED,
                             font=font(14, "bold" if selected else "normal"))
        if name in PAGES:  # Save only makes sense where there is something to save
            self.footer.grid(row=1, column=0, sticky="ew")
        else:
            self.footer.grid_forget()
        if name == "Usage":
            self._refresh_usage()

    # ---- usage -----------------------------------------------------------------

    def _usage_page(self):
        page = self._page("Usage", "What Winston has sent to Claude, and roughly what it cost")

        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.grid(row=2, column=0, sticky="ew", padx=22)
        self.tiles = {}
        for column, period in enumerate(("Today", "Last 7 days", "All time")):
            tiles.grid_columnconfigure(column, weight=1, uniform="tiles")
            tile = card(tiles)
            tile.grid(row=0, column=column, sticky="ew", padx=6)
            ctk.CTkLabel(tile, text=period.upper(), text_color=t.MUTED, font=font(11, "bold")).pack(anchor="w", padx=18, pady=(16, 0))
            cost = ctk.CTkLabel(tile, text="$0.00", text_color=t.TEXT, font=font(30, "bold"))
            cost.pack(anchor="w", padx=18, pady=(2, 0))
            detail = ctk.CTkLabel(tile, text="", text_color=t.MUTED, font=font(12))
            detail.pack(anchor="w", padx=18, pady=(0, 16))
            self.tiles[period] = (cost, detail)

        now = card(page)
        now.grid(row=3, column=0, sticky="ew", padx=28, pady=(14, 0))
        now.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(now, text="RIGHT NOW", text_color=t.MUTED, font=font(11, "bold")).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 0))
        self.model_label = ctk.CTkLabel(now, text="", text_color=t.TEXT, font=font(18, "bold"))
        self.model_label.grid(row=1, column=0, sticky="w", padx=18)
        self.chips = ctk.CTkFrame(now, fg_color="transparent")
        self.chips.grid(row=2, column=0, sticky="w", padx=14, pady=(8, 16))

        models = card(page)
        models.grid(row=4, column=0, sticky="ew", padx=28, pady=(14, 0))
        models.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(models, text="BY MODEL, ALL TIME", text_color=t.MUTED, font=font(11, "bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(16, 6))
        self.model_rows = ctk.CTkFrame(models, fg_color="transparent")
        self.model_rows.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))
        self.model_rows.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(page, justify="left", anchor="w", wraplength=640, text_color=t.FAINT, font=font(12), text=(
            "Costs are estimates from list prices and leave out web search fees. Your real bill and remaining "
            "credit are in the Claude Console. Tokens in includes screenshots and the conversation so far, "
            "which is re-sent with each request.")).grid(row=5, column=0, sticky="w", padx=30, pady=(14, 8))
        actions = ctk.CTkFrame(page, fg_color="transparent")
        actions.grid(row=6, column=0, sticky="w", padx=28, pady=(0, 24))
        self._ghost(actions, "Refresh", self._refresh_usage).pack(side="left")
        self._ghost(actions, "Open Claude Console billing",
                    lambda: os.startfile("https://platform.claude.com/settings/billing")).pack(side="left", padx=8)
        return page

    def _chip(self, text: str, color: str = t.MUTED) -> None:
        ctk.CTkLabel(self.chips, text=text, text_color=color, fg_color=t.BG, corner_radius=8, height=26,
                     font=font(12), padx=10).pack(side="left", padx=4)

    def _ghost(self, parent, text: str, command, **kw) -> ctk.CTkButton:
        return ctk.CTkButton(parent, text=text, command=command, height=34, corner_radius=10, font=font(13),
                             fg_color=t.CARD, hover_color=t.CARD_HOVER, border_width=1, border_color=t.BORDER,
                             text_color=t.TEXT, **kw)

    def _refresh_usage(self) -> None:
        cfg = self.cfg
        shown = next((name for name, model in MODELS.items() if model == cfg.claude_model), cfg.claude_model)
        self.model_label.configure(text=shown)
        for chip in self.chips.winfo_children():
            chip.destroy()
        self._chip(cfg.claude_model)
        self._chip(f"{cfg.claude_effort} effort")
        if cfg.claude_fast:
            self._chip("fast mode", t.WARN)
        if os.environ.get("ANTHROPIC_API_KEY"):
            self._chip("API key loaded", t.GOOD)
        else:
            self._chip("no API key", t.DANGER)
        self._chip("hearing on graphics card" if getattr(self.app.stt, "device", "") == "cuda" else "hearing on processor")

        listening = self.app.handsfree.active
        self.mic_dot.configure(text_color=t.GOOD if listening else t.FAINT)
        self.mic_label.configure(text="Microphone on" if listening else "Microphone off")

        data = usage.summary()
        for period, (cost, detail) in self.tiles.items():
            row = data["periods"][period]
            cost.configure(text=f"${row['cost']:.2f}" + ("+" if row["unpriced"] else ""))
            requests = "1 request" if row["calls"] == 1 else f"{row['calls']:,} requests"
            detail.configure(text=f"{requests}  ·  {compact(row['input'])} in  ·  {compact(row['output'])} out")

        for child in self.model_rows.winfo_children():
            child.destroy()
        if not data["models"]:
            ctk.CTkLabel(self.model_rows, text="Nothing yet. Say \"Hey " + self.app.name + "\" to get started.",
                         text_color=t.FAINT, font=font(13)).grid(row=0, column=0, sticky="w", pady=4)
        ranked = sorted(data["models"].items(), key=lambda kv: -kv[1]["cost"])
        for index, (model, row) in enumerate(ranked):
            ctk.CTkLabel(self.model_rows, text=model, text_color=t.TEXT, font=font(13)).grid(row=index, column=0, sticky="w", pady=3)
            ctk.CTkLabel(self.model_rows, text=f"{row['calls']:,} requests  ·  {compact(row['input'])} in  ·  {compact(row['output'])} out",
                         text_color=t.MUTED, font=font(12)).grid(row=index, column=1, sticky="e", padx=18)
            ctk.CTkLabel(self.model_rows, text=f"${row['cost']:.2f}" + ("+" if row["unpriced"] else ""),
                         text_color=t.TEXT, font=font(13, "bold"), width=64, anchor="e").grid(row=index, column=2, sticky="e")

    # ---- settings ----------------------------------------------------------------

    def _settings_page(self, title: str, subtitle: str, rows):
        page = self._page(title, subtitle)
        box = card(page)
        box.grid(row=2, column=0, sticky="ew", padx=28, pady=(0, 24))
        box.grid_columnconfigure(0, weight=1)
        for index, (key, label, kind, hint) in enumerate(rows):
            if index:
                ctk.CTkFrame(box, fg_color=t.BORDER, height=1, corner_radius=0).grid(
                    row=index * 2 - 1, column=0, columnspan=2, sticky="ew", padx=18)
            text = ctk.CTkFrame(box, fg_color="transparent")
            text.grid(row=index * 2, column=0, sticky="w", padx=18, pady=12)
            ctk.CTkLabel(text, text=label, text_color=t.TEXT, font=font(14), anchor="w").pack(anchor="w")
            if key == "claude_model":
                self.model_hint = ctk.CTkLabel(text, text="", text_color=t.MUTED, font=font(12), anchor="w")
                self.model_hint.pack(anchor="w")
            elif hint:
                ctk.CTkLabel(text, text=hint, text_color=t.MUTED, font=font(12), anchor="w", justify="left",
                             wraplength=380).pack(anchor="w")
            self._control(box, key, kind).grid(row=index * 2, column=1, sticky="e", padx=18, pady=12)
        return page

    def _control(self, parent, key: str, kind):
        value = getattr(self.cfg, key)
        menu_style = dict(height=34, corner_radius=10, font=font(13), dropdown_font=font(13), fg_color=t.BG,
                          button_color=t.BORDER, button_hover_color=t.FAINT, text_color=t.TEXT,
                          dropdown_fg_color=t.CARD, dropdown_hover_color=t.CARD_HOVER, dropdown_text_color=t.TEXT)
        if kind == "bool":
            var = tk.BooleanVar(value=bool(value))
            widget = ctk.CTkSwitch(parent, text="", variable=var, width=46, progress_color=t.ACCENT,
                                   fg_color=t.BORDER, button_color="#FFFFFF", button_hover_color="#E5E7EB")
        elif kind == "models":
            shown = next((name for name, model in MODELS.items() if model == value), value)
            var = tk.StringVar(value=shown)
            widget = ctk.CTkOptionMenu(parent, variable=var, values=list(MODELS), width=220,
                                       command=lambda _=None: self._model_changed(), **menu_style)
            self.model_var = var
            self.win.after(0, self._model_changed)
        elif kind == "voices":
            var = tk.StringVar(value=str(value))
            widget = ctk.CTkOptionMenu(parent, variable=var, values=self._voices(), width=220, **menu_style)
        elif isinstance(kind, list) and len(kind) <= 3:
            var = tk.StringVar(value=str(value))
            widget = ctk.CTkSegmentedButton(parent, variable=var, values=kind, height=34, corner_radius=10,
                                            font=font(13), fg_color=t.BG, unselected_color=t.BG,
                                            unselected_hover_color=t.CARD_HOVER, selected_color=t.ACCENT,
                                            selected_hover_color=t.ACCENT_HOVER, text_color=t.TEXT)
        elif isinstance(kind, list):
            var = tk.StringVar(value=str(value))
            widget = ctk.CTkOptionMenu(parent, variable=var, values=kind, width=220, **menu_style)
        else:
            var = tk.StringVar(value=str(value))
            widget = ctk.CTkEntry(parent, textvariable=var, width=220 if kind == "text" else 90, height=34,
                                  corner_radius=10, font=font(13), fg_color=t.BG, border_color=t.BORDER,
                                  border_width=1, text_color=t.TEXT, justify="left" if kind == "text" else "center")
        self.vars[key] = (var, kind if isinstance(kind, str) else "text")
        return widget

    def _model_changed(self) -> None:
        model = MODELS.get(self.model_var.get(), self.model_var.get())
        self.model_hint.configure(text=MODEL_NOTES.get(model, model))

    def _voices(self) -> list[str]:
        try:
            voices = sorted(self.app.tts.kokoro.get_voices())
            english = [v for v in voices if v[:1] in "ab"]
            return english or voices
        except Exception:
            return FALLBACK_VOICES

    # ---- app page ----------------------------------------------------------------

    def _app_page(self):
        page = self._page("App", "Shortcuts, files and housekeeping")
        cfg = self.cfg
        keys = card(page)
        keys.grid(row=2, column=0, sticky="ew", padx=28)
        keys.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(keys, text="KEYBOARD", text_color=t.MUTED, font=font(11, "bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(16, 6))
        shortcuts = [
            ("Talk to " + self.app.name, "hold " + cfg.hotkey_assistant), ("Dictate into any app", "hold " + cfg.hotkey_dictate),
            ("Read selected text aloud", cfg.hotkey_read_selection), ("Microphone on / off", cfg.hotkey_listen),
            ("New conversation", cfg.hotkey_new_chat), ("Open this window", cfg.hotkey_settings), ("Stop everything", "esc"),
        ]
        for row, (what, combo) in enumerate(shortcuts, start=1):
            ctk.CTkLabel(keys, text=what, text_color=t.TEXT, font=font(13)).grid(row=row, column=0, sticky="w", padx=18, pady=4)
            ctk.CTkLabel(keys, text=combo.replace("+", " + ").title().replace("Hold ", "hold "), text_color=t.MUTED,
                         fg_color=t.BG, corner_radius=8, height=26, padx=10,
                         font=ctk.CTkFont(family="Consolas", size=12)).grid(row=row, column=1, sticky="e", padx=18, pady=4)
        ctk.CTkLabel(keys, text="Change these by editing config.json.", text_color=t.FAINT, font=font(12)).grid(
            row=len(shortcuts) + 1, column=0, sticky="w", padx=18, pady=(6, 16))

        tools = card(page)
        tools.grid(row=3, column=0, sticky="ew", padx=28, pady=(14, 24))
        ctk.CTkLabel(tools, text="ACTIONS", text_color=t.MUTED, font=font(11, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(16, 8))
        actions = [
            ("Add to Start menu and desktop", self._make_shortcuts),
            ("Open build folder", lambda: os.startfile(self.app.workspace_path())),
            ("Open log", lambda: self._open_file(ROOT / "winston.log")),
            ("Open config.json", lambda: self._open_file(CONFIG_PATH)),
            ("New conversation", self.app._new_chat),
        ]
        for index, (text, command) in enumerate(actions):
            tools.grid_columnconfigure(index % 2, weight=1, uniform="actions")
            self._ghost(tools, text, command).grid(row=1 + index // 2, column=index % 2, sticky="ew",
                                                   padx=(18, 6) if index % 2 == 0 else (6, 18), pady=5)
        ctk.CTkButton(tools, text="Quit " + self.app.name, command=self.app.quit, height=34, corner_radius=10,
                      font=font(13), fg_color="transparent", hover_color="#3A1D22", border_width=1,
                      border_color="#5B2A31", text_color=t.DANGER).grid(
            row=1 + len(actions) // 2, column=1, sticky="ew", padx=(6, 18), pady=(5, 18))
        return page

    # ---- behaviour ----------------------------------------------------------------

    def collect(self) -> dict:
        """Read the form into {setting: value}. Raises ValueError naming the bad field."""
        labels = {key: label for _, rows in PAGES.values() for key, label, _, _ in rows}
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
                raise ValueError(f"\"{raw}\" isn't a number. Check \"{labels[key]}\".") from None
            if values[key] == "" and key in ("wake_word", "claude_model", "tts_voice", "workspace"):
                raise ValueError(f"\"{labels[key]}\" can't be empty.")
        return values

    def _save(self, restart: bool = False) -> None:
        try:
            values = self.collect()
        except ValueError as exc:
            self.status.configure(text=str(exc), text_color=t.DANGER)
            return
        save_overrides(values)
        if restart:
            self.app.restart()
        else:
            self.status.configure(text="Saved. Restart Winston to apply.", text_color=t.GOOD)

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


def set_window_icon(win) -> None:
    """Give a window the Winston icon in its title bar and on the taskbar."""
    try:
        from .tray import icon_image
        icon = ROOT / "winston.ico"
        if not icon.exists():
            icon_image(256).save(icon, format="ICO", sizes=[(256, 256), (48, 48), (32, 32), (16, 16)])
        win.after(300, lambda: win.winfo_exists() and win.iconbitmap(str(icon)))  # CTk sets its own at 200 ms
    except Exception:
        pass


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
