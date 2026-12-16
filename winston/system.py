"""Everything that differs between Windows and macOS lives here, so the rest reads the same on both."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"

OS_NAME = "Mac" if MAC else "Windows PC" if WINDOWS else "Linux PC"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # keeps helper processes from flashing a console
SHELL_TOOL = "run_powershell" if WINDOWS else "run_shell"
SHELL_NAME = "PowerShell" if WINDOWS else "shell"
FONT = "Segoe UI" if WINDOWS else "Helvetica Neue"
MONO_FONT = "Consolas" if WINDOWS else "Menlo"
PASTE = ("ctrl", "v") if not MAC else ("command", "v")
COPY = ("ctrl", "c") if not MAC else ("command", "c")
SCROLL_STEP = 120 if WINDOWS else 4  # one wheel notch on Windows; lines elsewhere

# Key names Claude may use, mapped to what this OS calls them.
if MAC:
    OS_KEYS = {"super": "command", "cmd": "command", "meta": "command", "windows": "command", "win": "command",
               "alt": "option"}
else:
    OS_KEYS = {"super": "win", "cmd": "win", "meta": "win", "windows": "win", "command": "win", "option": "alt"}


def key_label(combo: str) -> str:
    """A hotkey as the user's keyboard labels it: on a Mac, alt is Option and win is Cmd."""
    if not MAC:
        return combo
    return "+".join({"alt": "option", "win": "cmd"}.get(part, part) for part in combo.split("+"))


# ---- opening things ----------------------------------------------------------------

def open_target(target: str) -> None:
    """Open a website, file, folder or program the way the OS would. Raises if it can't."""
    target = os.path.expandvars(os.path.expanduser(target)) if not target.startswith(("http://", "https://")) else target
    if WINDOWS:
        os.startfile(target)  # noqa: S606 - opening things is the point
        return
    opener = "open" if MAC else "xdg-open"
    done = subprocess.run([opener, target], capture_output=True, text=True, timeout=30)
    if done.returncode != 0 and MAC:  # not a path or URL: try it as an app name, e.g. "Safari"
        done = subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        raise OSError(done.stderr.strip() or f"Could not open {target}")


def open_in_editor(path: Path) -> None:
    if WINDOWS:
        subprocess.Popen(["notepad.exe", str(path)])
    elif MAC:
        subprocess.Popen(["open", "-t", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def shell_command(command: str) -> list[str]:
    if WINDOWS:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    shell = "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/sh"
    return [shell, "-lc", command] if shell.endswith("zsh") else [shell, "-c", command]


def chime() -> None:
    """A short sound that says "I heard my name". Never fatal."""
    def play() -> None:
        try:
            if WINDOWS:
                import winsound
                winsound.Beep(880, 70)
            elif MAC:
                subprocess.run(["afplay", "/System/Library/Sounds/Tink.aiff"], timeout=5)
        except Exception:
            pass
    threading.Thread(target=play, daemon=True).start()


def alert(message: str) -> None:
    """Tell the user something when there may be no console to print to."""
    print(message)
    if WINDOWS:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "Winston", 0x40)
        except Exception:
            pass


def use_real_pixels() -> None:
    """Make screenshots and mouse coordinates use real pixels on scaled Windows displays."""
    if WINDOWS:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


# ---- one copy at a time, and "show your window" from a second launch ---------------------

_SHOW_EVENT = "WinstonShowWindow"
_LOCK_FILE = Path.home() / ".winston.lock"
_SOCKET_FILE = Path.home() / ".winston.sock"
_lock = None


def claim_single_instance() -> bool:
    """Two copies would both hear the microphone and both answer. Allow only one."""
    global _lock
    if WINDOWS:
        import ctypes
        _lock = ctypes.windll.kernel32.CreateMutexW(None, False, "WinstonVoiceAssistant")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    import fcntl
    handle = open(_LOCK_FILE, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)  # dropped by the OS if this copy dies
    except OSError:
        handle.close()
        return False
    _lock = handle
    return True


def release_single_instance() -> None:
    global _lock
    if not _lock:
        return
    if WINDOWS:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(_lock)
    else:
        _lock.close()
        try:
            _SOCKET_FILE.unlink()
        except OSError:
            pass
    _lock = None


def ask_running_copy_to_show_window() -> bool:
    """Starting Winston a second time just brings up the first copy's window."""
    if WINDOWS:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenEventW.restype = ctypes.c_void_p
        handle = kernel32.OpenEventW(0x0002, False, _SHOW_EVENT)  # EVENT_MODIFY_STATE
        if not handle:
            return False  # a copy from before this feature existed
        kernel32.SetEvent(ctypes.c_void_p(handle))
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return True
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(_SOCKET_FILE))
            client.sendall(b"show")
        return True
    except OSError:
        return False


def listen_for_show_requests(show) -> None:
    """Call show() whenever a second launch asks for the window. Only the copy holding the lock calls this."""
    if WINDOWS:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateEventW.restype = ctypes.c_void_p
        handle = kernel32.CreateEventW(None, False, False, _SHOW_EVENT)
        if not handle:
            return

        def wait() -> None:
            while kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF) == 0:
                show()
    else:
        import socket
        try:
            try:
                _SOCKET_FILE.unlink()  # left behind by a copy that crashed
            except FileNotFoundError:
                pass
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            old_mask = os.umask(0o177)  # only this user may connect
            try:
                listener.bind(str(_SOCKET_FILE))
            finally:
                os.umask(old_mask)
            listener.listen(2)
        except OSError as exc:
            print(f"[window] a second launch won't be able to raise the window: {exc!r}")
            return

        def wait() -> None:
            while True:
                try:
                    connection, _ = listener.accept()
                    connection.close()
                except OSError:
                    return
                show()

    threading.Thread(target=wait, daemon=True).start()


# ---- shortcuts ---------------------------------------------------------------------

SHORTCUT_LABEL = "Add to Start menu and desktop" if WINDOWS else "Add to desktop"


def make_shortcuts(root: Path, icon: Path) -> list[str]:
    """Create launchers for Winston. Returns the paths made."""
    if WINDOWS:
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        script = (
            "$w = New-Object -ComObject WScript.Shell; $made = @(); "
            "foreach ($folder in 'Programs','Desktop') { "
            "$path = Join-Path ([Environment]::GetFolderPath($folder)) 'Winston.lnk'; "
            "$s = $w.CreateShortcut($path); $s.TargetPath = $env:W_TARGET; $s.Arguments = '-m winston --window'; "
            "$s.WorkingDirectory = $env:W_ROOT; $s.IconLocation = $env:W_ICON; "
            "$s.Description = 'Winston voice assistant'; $s.Save(); $made += $path }; $made"
        )
        env = dict(os.environ, W_TARGET=pythonw, W_ROOT=str(root), W_ICON=str(icon))
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                              capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip() or "PowerShell failed")
        return [line for line in done.stdout.splitlines() if line.strip()]
    # macOS: a double-clickable file that runs Winston in Terminal. Going through Terminal means the
    # microphone, screen and keyboard permissions you gave Terminal apply to it.
    import shlex
    launcher = Path.home() / "Desktop" / "Winston.command"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f"#!/bin/bash\ncd {shlex.quote(str(root))} || exit 1\nexec ./run.sh\n", encoding="utf-8")
    launcher.chmod(0o755)
    return [str(launcher)]
