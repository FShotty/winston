"""Checks that need no API key, microphone or speakers. Run: .venv\\Scripts\\python.exe tests\\test_offline.py

The agent loop is exercised against a scripted stand-in for the Claude API, so this proves the
loop's bookkeeping (results, ordering, cancel, rollback), not that the real API accepts the requests.
"""
from __future__ import annotations

import base64
import io
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import anthropic  # noqa: E402
from PIL import Image  # noqa: E402

from winston import brain as brain_module  # noqa: E402
from winston import computer as computer_module  # noqa: E402
from winston.computer import Computer, _combo, fit_size  # noqa: E402
from winston.config import Config  # noqa: E402
from winston.tools import Tools  # noqa: E402

passed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed
    if not condition:
        raise AssertionError(f"{name} {detail}")
    passed += 1
    print(f"  ok  {name}")


# ---- screen executor ---------------------------------------------------------
print("computer")
fw, fh = fit_size(1920, 1080, 1600)
check("1920x1080 scales to about 1600 wide, same shape", 1540 <= fw <= 1600 and abs(fw / fh - 16 / 9) < 0.01, f"{fw}x{fh}")
w, h = fit_size(3840, 2160, 4000)
check("4K fits the model's image limits", computer_module._fits(w, h, 2576), f"{w}x{h}")
check("small screens are left alone", fit_size(1280, 720, 1600) == (1280, 720))

pc = Computer(1600)
shot = pc.run("screenshot", {})
image = Image.open(io.BytesIO(base64.standard_b64decode(shot[0]["source"]["data"])))
check("screenshot is a PNG image block", shot[0]["type"] == "image" and shot[0]["source"]["media_type"] == "image/png")
check("screenshot has the advertised size", image.size == (pc.shot_w, pc.shot_h), f"{image.size}")
check("screenshot fits the image limits", computer_module._fits(*image.size, 2576))
check("corner maps to the screen corner", pc._to_screen((pc.shot_w - 1, pc.shot_h - 1))[0] >= pc.left + pc.width - 3)
check("out-of-range clicks are clamped", pc._to_screen((99999, -5)) == pc._to_screen((pc.shot_w - 1, 0)))
zoomed = pc.run("zoom", {"region": [0, 0, 400, 300]})
zimg = Image.open(io.BytesIO(base64.standard_b64decode(zoomed[0]["source"]["data"])))
check("zoom fits within screenshot size", zimg.width <= pc.shot_w and zimg.height <= pc.shot_h, f"{zimg.size}")
check("cursor position is reported as text", pc.run("cursor_position", {}).startswith("X="))
check("key names map to Windows keys", _combo("ctrl+Return") == ["ctrl", "enter"] and _combo("super+d") == ["win", "d"]
      and _combo("alt+Tab") == ["alt", "tab"] and _combo("Page_Down") == ["pagedown"])
try:
    pc.run("teleport", {})
    check("unknown member raises", False)
except ValueError:
    check("unknown member raises", True)

# ---- direct tools ------------------------------------------------------------
print("tools")
asked: list[str] = []
answer = {"value": False}


def confirm(title: str, detail: str) -> bool:
    asked.append(title)
    return answer["value"]


with tempfile.TemporaryDirectory() as tmp:
    workspace = Path(tmp) / "ws"
    tools = Tools(workspace, confirm)
    out = tools.run("write_file", {"path": "game/index.html", "content": "<h1>hi</h1>"})
    check("writes inside the workspace without asking", (workspace / "game/index.html").exists() and not asked, out)
    check("reads it back", tools.run("read_file", {"path": "game/index.html"}) == "<h1>hi</h1>")
    outside = Path(tmp) / "outside.txt"
    out = tools.run("write_file", {"path": str(outside), "content": "x"})
    check("a denied write outside the workspace writes nothing", not outside.exists() and len(asked) == 1, out)
    out = tools.run("write_file", {"path": "../escape.txt", "content": "x"})
    check("'..' cannot escape the workspace unasked", not (Path(tmp) / "escape.txt").exists() and len(asked) == 2)
    out = tools.run("run_powershell", {"command": "Write-Output hello", "reason": "test"})
    check("a denied command does not run", "declined" in out and len(asked) == 3, out)
    answer["value"] = True
    out = tools.run("run_powershell", {"command": "Write-Output hello", "reason": "test"})
    check("an approved command runs", "Exit code 0" in out and "hello" in out, out)

# ---- agent loop against a scripted API -----------------------------------------


class FakeStream:
    def __init__(self, text: str, content: list, stop_reason: str, on_text=None):
        self._text, self._content, self._stop, self._on_text = text, content, stop_reason, on_text

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def text_stream(self):
        for i in range(0, len(self._text), 7):  # dribble out in small pieces like real deltas
            if self._on_text:
                self._on_text()
            yield self._text[i:i + 7]

    def get_final_message(self):
        usage = NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return NS(content=self._content, stop_reason=self._stop, usage=usage)


def text_block(text):
    return NS(type="text", text=text)


def tool_use(id_, name, input_, toolset=None):
    return NS(type="tool_use", id=id_, name=name, input=input_, toolset_name=toolset)


class FakeComputer:
    def __init__(self):
        self.ran = []

    def describe(self, name, args):
        return name

    def run(self, name, args):
        self.ran.append(name)
        if name == "left_click" and args.get("fail"):
            raise RuntimeError("click failed")
        return [{"type": "image"}] if name == "screenshot" else "OK"


def make_brain(script, tmp):
    os.environ.setdefault("ANTHROPIC_API_KEY", "test-key-not-real")
    cfg = Config(workspace=str(Path(tmp) / "ws"))
    b = brain_module.Brain(cfg, confirm=lambda t, d: True, on_status=lambda s: None)
    b.computer = FakeComputer()
    requests = []

    def stream(**kwargs):
        requests.append({"messages": list(kwargs["messages"]), "kwargs": kwargs})
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    b.client = NS(beta=NS(messages=NS(stream=stream)))
    return b, requests


print("agent loop")
with tempfile.TemporaryDirectory() as tmp:
    spoken: list[str] = []
    b, requests = make_brain([
        FakeStream("Opening it now. ", [
            text_block("Opening it now. "),
            tool_use("t1", "screenshot", {}, "computer"),
            tool_use("t2", "left_click", {"coordinate": [5, 5], "fail": True}, "computer"),
            tool_use("t3", "type", {"text": "hi"}, "computer"),
            tool_use("t4", "write_file", {"path": "a.txt", "content": "A"}),
        ], "tool_use"),
        FakeStream("All done. It worked!", [text_block("All done. It worked!")], "end_turn"),
    ], tmp)
    b.respond("open youtube", spoken.append)
    check("sentences are spoken one at a time", spoken == ["Opening it now.", "All done.", "It worked!"], str(spoken))
    results = requests[1]["messages"][-1]["content"]
    check("every tool call gets exactly one result, in order", [r["tool_use_id"] for r in results] == ["t1", "t2", "t3", "t4"])
    check("computer results carry toolset_name", all(r.get("toolset_name") == "computer" for r in results[:3]))
    check("other tools' results do not", "toolset_name" not in results[3])
    check("a failed action is reported as an error", results[1].get("is_error") and "click failed" in results[1]["content"])
    check("later computer actions in the batch are skipped", results[2]["content"] == brain_module.NOT_EXECUTED
          and b.computer.ran == ["screenshot", "left_click"])
    check("non-computer tools still run after a computer failure", (Path(tmp) / "ws" / "a.txt").read_text() == "A")
    kwargs = requests[0]["kwargs"]
    check("request uses the configured model and the computer toolset",
          kwargs["model"] == "claude-opus-5-5" and {"type": "computer_toolset_20260801"} in kwargs["tools"])
    check("first message carries the date", requests[0]["messages"][0]["content"][0]["text"].startswith("["))
    check("history ends on the assistant's reply", b.messages[-1]["role"] == "assistant" and len(b.messages) == 4)

    # Stop pressed while Claude is talking: nothing more is spoken, no tool runs, history stays valid.
    spoken.clear()
    b2, requests2 = make_brain([], tmp)
    b2.client.beta.messages.stream = lambda **kw: FakeStream(
        "First sentence. Second sentence. ", [tool_use("x1", "left_click", {}, "computer")], "tool_use",
        on_text=lambda: b2.cancel.set())
    b2.respond("do a thing", spoken.append)
    check("stop cuts the reply off and runs no tools", spoken == [] and b2.computer.ran == [], str(spoken))
    check("after a stop the next request merges cleanly", b2._add_user_text("again") is None and len(b2.messages) == 1)

    # Stop pressed between two actions of one batch.
    b3, requests3 = make_brain([], tmp)

    def cancel_after_first(name, args):
        b3.computer.ran.append(name)
        b3.cancel.set()
        return "OK"

    b3.computer.run = cancel_after_first
    b3.client.beta.messages.stream = lambda **kw: FakeStream("", [
        tool_use("c1", "left_click", {}, "computer"), tool_use("c2", "type", {"text": "x"}, "computer")], "tool_use")
    b3.respond("two steps", lambda s: None)
    last = b3.messages[-1]["content"]
    check("a stop mid-batch still answers every call", [r["tool_use_id"] for r in last] == ["c1", "c2"]
          and last[1]["content"] == brain_module.CANCELLED and b3.computer.ran == ["left_click"])

    # An API failure must not leave a dangling user message.
    spoken.clear()
    b4, _ = make_brain([anthropic.APIConnectionError(request=None)], tmp)
    b4.respond("hello", spoken.append)
    check("a connection error is spoken and the turn rolled back", b4.messages == [] and "reach Claude" in spoken[0], str(spoken))

    # No API key at all: the real SDK client, no network involved (it fails before sending).
    spoken.clear()
    saved = {k: os.environ.pop(k, None) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    try:
        b6 = brain_module.Brain(Config(workspace=str(Path(tmp) / "ws")), confirm=lambda t, d: True, on_status=lambda s: None)
        b6.client = anthropic.Anthropic(api_key=None, auth_token=None, max_retries=0)
        if b6.client.api_key is None and b6.client.auth_token is None:
            b6.respond("hello", spoken.append)
            check("a missing key is explained out loud", b6.messages == [] and "isn't set up" in spoken[0], str(spoken))
    finally:
        os.environ.update({k: v for k, v in saved.items() if v is not None})

    # Step limit.
    spoken.clear()
    b5, _ = make_brain([], tmp)
    b5.cfg.max_steps = 3
    b5.client.beta.messages.stream = lambda **kw: FakeStream("", [tool_use("s", "screenshot", {}, "computer")], "tool_use")
    b5.respond("loop forever", spoken.append)
    check("the step limit stops a runaway task", len(b5.computer.ran) == 3 and "step limit" in spoken[-1])

# ---- wake word ------------------------------------------------------------------
print("wake word")
from winston import wake  # noqa: E402
from winston.app import App  # noqa: E402

ex = lambda t: wake.extract_command(t, "Winston")  # noqa: E731
check("'Hey Winston, ...' gives the command", ex("Hey Winston, open my Google Calendar.") == "open my Google Calendar")
check("the name alone works", ex("Winston what's the weather") == "what's the weather")
check("lead-in words are allowed", ex("Okay, hey Winston. Play some music") == "Play some music")
check("just the name means 'I'm listening'", ex("Hey Winston?") == "")
check("misheard spellings still wake", ex("Hey Winstin, hello") == "hello" and ex("Hey Wynston, hello") == "hello")
check("the name mid-sentence does not wake", ex("I told Winston about it") is None)
check("ordinary speech does not wake", ex("Hey, when is dinner?") is None and ex("") is None)
check("similar words do not wake", ex("Hey Houston, we have a problem") is None and ex("Hey Wilson, catch") is None)
check("stop phrases are recognised", wake.is_stop("Stop.") and wake.is_stop("never mind") and not wake.is_stop("stop the video"))
check("yes/no must be the whole utterance", wake.yes_or_no("Yes.") == "yes" and wake.yes_or_no("No!") == "no"
      and wake.yes_or_no("yes delete everything and also") is None and wake.yes_or_no("I said no way to that") is None)


def route(text, in_followup=False, confirming=False, voice_confirm=True):
    stand_in = NS(cfg=Config(voice_confirm=voice_confirm), _confirming=confirming)
    return App._route(stand_in, text, in_followup)


check("a wake utterance is sent to Claude", route("Hey Winston, open my calendar") == ("ask", "open my calendar"))
check("speech without the name is ignored", route("open my calendar") == ("ignore", ""))
check("in the follow-up window no name is needed", route("and tomorrow?", in_followup=True) == ("ask", "and tomorrow?"))
check("'Winston, stop' stops", route("Winston, stop.") == ("stop", ""))
check("the bare name asks for the request", route("Hey Winston.") == ("attention", ""))
check("during a confirmation, 'yes' answers it", route("Yes.", confirming=True) == ("yes", ""))
check("during a confirmation, 'Winston, no' answers it", route("Winston, no.", confirming=True) == ("no", ""))
check("during a confirmation, other speech does nothing", route("Hey Winston, open my calendar", confirming=True) == ("ignore", "")
      and route("yes I love this song", confirming=True) == ("ignore", ""))
check("spoken approval can be switched off", route("yes", confirming=True, voice_confirm=False) == ("ignore", ""))

print(f"\n{passed} checks passed")
