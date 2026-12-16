"""Direct tools Claude can call besides driving the screen: open things, run commands, read/write files."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable

from . import system

_MAX_OUTPUT = 8000


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name, "description": description, "strict": True,
        "input_schema": {"type": "object", "properties": properties,
                         "required": required, "additionalProperties": False},
    }


if system.WINDOWS:
    _OPEN_HELP = ("Open a website, file, folder or program with its default handler, the same as the Windows Run box. "
                  "Use this instead of clicking through the Start menu or typing into an address bar: it is faster and "
                  "more reliable. Examples: 'https://www.youtube.com/results?search_query=lofi', 'notepad', 'chrome', "
                  "'C:\\\\Users\\\\me\\\\Documents\\\\notes.txt'.")
    _SHELL_HELP = "Run a PowerShell command on the user's PC and return its output."
else:
    _OPEN_HELP = ("Open a website, file, folder or app with its default handler, the same as the `open` command. "
                  "Use this instead of clicking through the Dock or Launchpad or typing into an address bar: it is "
                  "faster and more reliable. Examples: 'https://www.youtube.com/results?search_query=lofi', 'Safari', "
                  "'Notes', '~/Documents/notes.txt'.")
    _SHELL_HELP = "Run a shell command (zsh) on the user's computer and return its output."

DEFINITIONS = [
    _tool("open", _OPEN_HELP,
          {"target": {"type": "string", "description": "URL, path, or program name."}}, ["target"]),
    _tool(system.SHELL_TOOL,
          _SHELL_HELP + " The user is shown the command and "
          "must approve it first, so use it when a command is clearly the best way (installing, building, "
          "running code, file operations in bulk), not for things `open` or the file tools can do.",
          {"command": {"type": "string"},
           "reason": {"type": "string", "description": "One short plain-language sentence shown to the user."}},
          ["command", "reason"]),
    _tool("read_file", "Read a text file and return its contents.",
          {"path": {"type": "string", "description": "Absolute path, or relative to the workspace folder."}},
          ["path"]),
    _tool("write_file",
          "Create or overwrite a text file. Relative paths go in the workspace folder, which is the place for "
          "projects you build (games, scripts, sites). Writing outside the workspace asks the user first.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("confirm_with_user",
          "Ask the user a yes/no question on screen and by voice, and wait for the answer. You must call this "
          "before any action that is hard to undo or reaches other people: sending or posting anything, "
          "deleting, buying or paying, changing account or system settings, installing software.",
          {"question": {"type": "string", "description": "Say exactly what will happen if they agree."}},
          ["question"]),
]

NAMES = {d["name"] for d in DEFINITIONS}


class Tools:
    def __init__(self, workspace: Path, confirm: Callable[[str, str], bool], confirm_shell: bool = True):
        self.workspace = workspace
        self.confirm = confirm          # confirm(title, detail) -> bool
        self.confirm_shell = confirm_shell
        workspace.mkdir(parents=True, exist_ok=True)

    def describe(self, name: str, args: dict) -> str:
        if name == "open":
            return f"Opening {str(args.get('target', ''))[:60]}"
        if name == system.SHELL_TOOL:
            return "Running a command"
        if name == "write_file":
            return f"Writing {Path(str(args.get('path', ''))).name}"
        if name == "read_file":
            return f"Reading {Path(str(args.get('path', ''))).name}"
        return "Asking you"

    def run(self, name: str, args: dict) -> str:
        return getattr(self, f"_{name}")(**args)

    def _resolve(self, path: str) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(path)))
        return (p if p.is_absolute() else self.workspace / p).resolve()

    def _inside_workspace(self, path: Path) -> bool:
        try:
            path.relative_to(self.workspace.resolve())
            return True
        except ValueError:
            return False

    def _open(self, target: str) -> str:
        system.open_target(target)
        return f"Opened {target}. Take a screenshot if you need to see the result."

    def _run_shell(self, command: str, reason: str) -> str:
        if self.confirm_shell and not self.confirm(f"Run this command? {reason}", command):
            return "The user declined to run this command."
        try:
            done = subprocess.run(
                system.shell_command(command),
                capture_output=True, text=True, timeout=180, cwd=self.workspace,
                creationflags=system.NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            return "The command was stopped after 180 seconds without finishing."
        output = (done.stdout + ("\n[stderr]\n" + done.stderr if done.stderr.strip() else "")).strip()
        if len(output) > _MAX_OUTPUT:
            output = output[:_MAX_OUTPUT // 2] + "\n...[output trimmed]...\n" + output[-_MAX_OUTPUT // 2:]
        return f"Exit code {done.returncode}\n{output or '(no output)'}"

    _run_powershell = _run_shell  # the tool's name on Windows

    def _read_file(self, path: str) -> str:
        target = self._resolve(path)
        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > 100_000:
            text = text[:100_000] + "\n...[file trimmed at 100,000 characters]"
        return text

    def _write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        if not self._inside_workspace(target):
            verb = "Overwrite" if target.exists() else "Create"
            if not self.confirm(f"{verb} a file outside the workspace?", str(target)):
                return "The user declined this file write."
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {target}"

    def _confirm_with_user(self, question: str) -> str:
        return "The user said yes." if self.confirm(question, "") else "The user said no. Do not do it."
