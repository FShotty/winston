"""Checks that need no API key, microphone or speakers.
Run: .venv\\Scripts\\python.exe tests\\test_offline.py   (on a Mac: .venv/bin/python tests/test_offline.py)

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

# Never let test traffic land in the real usage log or settings file.
from winston import settings_ui, system, usage  # noqa: E402

_scratch = Path(tempfile.mkdtemp())
usage.LOG_PATH = _scratch / "usage.jsonl"
settings_ui.CONFIG_PATH = _scratch / "config.json"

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
check("screenshot is a JPEG image block", shot[0]["type"] == "image" and shot[0]["source"]["media_type"] == "image/jpeg")
png = Computer(1600, "png").run("screenshot", {})
check("PNG is still available", png[0]["source"]["media_type"] == "image/png")
# Compared on a fixed photo-like picture: which is smaller for the real screen depends on what is on it.
import numpy as _np  # noqa: E402

_grain = _np.random.default_rng(7).integers(0, 40, (360, 640, 3))  # a soft gradient with film grain, like a photo
_noise = Image.fromarray((_np.linspace(40, 200, 640)[None, :, None] + _grain).astype("uint8"), "RGB")
check("JPEG is the smaller upload for detailed pictures",
      len(computer_module._image_block(_noise, "jpeg")[0]["source"]["data"])
      < len(computer_module._image_block(_noise, "png")[0]["source"]["data"]))
check("screenshot has the advertised size", image.size == (pc.shot_w, pc.shot_h), f"{image.size}")
check("screenshot fits the image limits", computer_module._fits(*image.size, 2576))
check("corner maps to the screen corner", pc._to_screen((pc.shot_w - 1, pc.shot_h - 1))[0] >= pc.left + pc.width - 3)
check("out-of-range clicks are clamped", pc._to_screen((99999, -5)) == pc._to_screen((pc.shot_w - 1, 0)))
zoomed = pc.run("zoom", {"region": [0, 0, 400, 300]})
zimg = Image.open(io.BytesIO(base64.standard_b64decode(zoomed[0]["source"]["data"])))
check("zoom fits within screenshot size", zimg.width <= pc.shot_w and zimg.height <= pc.shot_h, f"{zimg.size}")
check("cursor position is reported as text", pc.run("cursor_position", {}).startswith("X="))
if system.MAC:
    check("key names map to Mac keys", _combo("ctrl+Return") == ["ctrl", "enter"] and _combo("super+d") == ["command", "d"]
          and _combo("cmd+c") == ["command", "c"] and _combo("alt+Tab") == ["option", "tab"] and _combo("Page_Down") == ["pagedown"])
else:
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
    say_hello = "Write-Output hello" if system.WINDOWS else "echo hello"
    out = tools.run(system.SHELL_TOOL, {"command": say_hello, "reason": "test"})
    check("a denied command does not run", "declined" in out and len(asked) == 3, out)
    answer["value"] = True
    out = tools.run(system.SHELL_TOOL, {"command": say_hello, "reason": "test"})
    check("an approved command runs", "Exit code 0" in out and "hello" in out, out)
    from winston import tools as _tools_module
    names = [d["name"] for d in _tools_module.DEFINITIONS]
    check("the command tool is named for this computer's shell",
          names.count(system.SHELL_TOOL) == 1 and ("run_powershell" in names) == system.WINDOWS, str(names))
    prompt = brain_module._system_prompt("Winston")
    check("Claude is told which computer and shell it is on",
          f"`{system.SHELL_TOOL}`" in prompt and system.OS_NAME in prompt
          and ("Windows" in prompt) == system.WINDOWS and ("Command key" in prompt) == system.MAC)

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
    b.is_playing = lambda: None  # never ask this PC what it is playing
    requests = []

    def stream(**kwargs):
        requests.append({"messages": list(kwargs["messages"]), "kwargs": kwargs})
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    b.client = NS(beta=NS(messages=NS(stream=stream)))
    return b, requests


print("talking over media")
from winston import media  # noqa: E402

check("video and song addresses are recognised", all(media.starts_playback(u) for u in (
    "https://www.youtube.com/watch?v=dQw", "https://youtu.be/abc", "https://open.spotify.com/track/1", "spotify:track:1")))
check("searches, mail and programs are not", not any(media.starts_playback(u) for u in (
    "https://www.youtube.com/results?search_query=lofi", "https://mail.google.com", "notepad", "https://www.youtube.com/")))
with tempfile.TemporaryDirectory() as tmp:
    spoken, shown = [], []
    bm, _ = make_brain([
        FakeStream("Putting it on. ", [text_block("Putting it on. "),
                                       tool_use("m1", "open", {"target": "https://www.youtube.com/watch?v=abc"})], "tool_use"),
        FakeStream("Now playing Lofi Beats, 12 minutes 30 seconds.", [text_block("Now playing Lofi Beats, 12 minutes 30 seconds.")], "end_turn"),
    ], tmp)
    bm.tools._open = lambda target: "Opened."  # don't really open a browser
    bm.on_quiet = shown.append
    bm.respond("play lofi on youtube", spoken.append)
    check("after opening a video, the rest of the reply isn't spoken", spoken == ["Putting it on."] and bm.media_started, str(spoken))
    check("it is still shown in the window", shown == ["Now playing Lofi Beats, 12 minutes 30 seconds."], str(shown))

    spoken.clear(); shown.clear()
    state = {"playing": False}
    bc, _ = make_brain([
        FakeStream("On it. ", [text_block("On it. "), tool_use("c1", "left_click", {"coordinate": [5, 5]}, "computer")], "tool_use"),
        FakeStream("It's playing now.", [text_block("It's playing now.")], "end_turn"),
    ], tmp)
    bc.is_playing = lambda: state["playing"]
    original_run = bc.computer.run
    bc.computer.run = lambda name, args: (state.update(playing=True), original_run(name, args))[1]  # the click starts a video
    bc.on_quiet = shown.append
    bc.respond("play the first video", spoken.append)
    check("a video started by a click is noticed too", spoken == ["On it."] and shown == ["It's playing now."], f"{spoken} {shown}")

    spoken.clear(); shown.clear()
    state["playing"] = True  # music was already on before the request
    bd, _ = make_brain([
        FakeStream("Done.", [text_block("Done."), tool_use("d1", "left_click", {"coordinate": [5, 5]}, "computer")], "tool_use"),
        FakeStream("Your email is open.", [text_block("Your email is open.")], "end_turn"),
    ], tmp)
    bd.is_playing = lambda: state["playing"]
    bd.respond("open my email", spoken.append)
    check("music that was already playing doesn't silence her", spoken == ["Done.", "Your email is open."], str(spoken))
    bd.cfg.quiet_during_media = False
    bm2, _ = make_brain([
        FakeStream("Putting it on. ", [text_block("Putting it on. "),
                                       tool_use("m1", "open", {"target": "https://youtu.be/abc"})], "tool_use"),
        FakeStream("Enjoy.", [text_block("Enjoy.")], "end_turn")], tmp)
    bm2.cfg.quiet_during_media = False
    bm2.tools._open = lambda target: "Opened."
    spoken.clear()
    bm2.respond("play it", spoken.append)
    check("the setting turns it off", spoken == ["Putting it on.", "Enjoy."] and not bm2.media_started, str(spoken))

from winston.app import App as _App  # noqa: E402

_quiet_app = NS(brain=NS(media_started=True), _busy=True, _session_until=float("inf"))
check("while a video she started plays, the name is needed again", not _App._in_session(_quiet_app, 0.0))
_quiet_app.brain.media_started = False
check("and the conversation is back once it's cleared", _App._in_session(_quiet_app, 0.0))

print("taking turns")
import threading  # noqa: E402
from winston import wake  # noqa: E402
check("'okay, got it' said over her is an acknowledgement", wake.is_ack("Okay, got it.") and wake.is_ack("yeah yeah")
      and wake.is_ack("Mm-hmm."))
check("a real request is not", not wake.is_ack("okay open my email") and not wake.is_ack("") and not wake.is_ack("got it, now play music"))
with tempfile.TemporaryDirectory() as tmp:
    spoken = []
    bw, reqs = make_brain([FakeStream("(wait)", [text_block("(wait)")], "end_turn"),
                           FakeStream("Here's your sandwich recipe.", [text_block("Here's your sandwich recipe.")], "end_turn")], tmp)
    bw.respond("make me a", spoken.append)
    check("half a sentence gets no reply out loud", spoken == [] and bw.waiting and not bw.ignored, str(spoken))
    bw.respond("sandwich", spoken.append)
    sent = reqs[1]["messages"]
    check("the rest arrives with the first half still in the conversation",
          [m["role"] for m in sent] == ["user", "assistant", "user"] and sent[-1]["content"][0]["text"] == "sandwich"
          and "make me a" in sent[0]["content"][0]["text"] and spoken == ["Here's your sandwich recipe."] and not bw.waiting)
    check("Claude is told to wait, not ask 'Make me what?'", "(wait)" in brain_module.SYSTEM and "three-word question" not in brain_module.SYSTEM)

    # The user carries on talking while Claude is still thinking about the first half: that attempt is
    # dropped, and the two halves reach Claude as one message.
    spoken.clear()
    holder = {}
    bj, reqs = make_brain([FakeStream("Make it what?", [text_block("Make it what?")], "end_turn",
                                      on_text=lambda: holder["b"].interrupt()),
                           FakeStream("Done.", [text_block("Done.")], "end_turn")], tmp)
    holder["b"] = bj
    bj.respond("um just make it", spoken.append)
    bj.respond("shorter so it fits on one page", spoken.append)
    last = reqs[1]["messages"]
    check("a dropped first half and the rest join into one request",
          len(last) == 1 and [c["text"].split("] ")[-1] for c in last[0]["content"]] == ["um just make it", "shorter so it fits on one page"]
          and spoken == ["Done."], f"{spoken} {last}")


def fake_app(heard: str, **state):
    """An App with stand-ins for the microphone, voice and Claude, to test what it does with what it hears."""
    calls = []
    a = _App.__new__(_App)
    a.cfg = Config(); a.name = "Winston"
    a.stt = NS(transcribe=lambda audio: heard)
    a.tts = NS(stop=lambda: calls.append("tts.stop"), resume=lambda: calls.append("tts.resume"), pause=lambda: None,
               speaking=False, paused=True)
    a.brain = NS(interrupt=lambda: calls.append("interrupt"), media_started=False, ignored=False)
    a.overlay = NS(set=lambda *x: None, answer=lambda v: None)
    a.handsfree = NS(active=True, in_speech=False, muted=False, resume_echo=lambda: calls.append("resume_echo"))
    a.jobs = NS(put=lambda job: calls.append("ask"))
    a._speech_started, a._session_until, a._busy, a._session_pill = 0.0, float("inf"), False, False
    a._confirming, a._barged, a._false_barges, a._held, a._held_token, a._reply_started = False, False, 0, "", 0, False
    a._pending, a._pending_lock, a._ask_queued, a._wait_token = [], threading.Lock(), False, 0
    a.recorder = NS(active=False)
    a._chime = lambda: None
    for k, v in state.items():
        setattr(a, k, v)
    a._on_utterance(None)
    calls_app[0] = a
    return calls


calls_app = [None]


calls = fake_app("shorter so it fits on one page", _busy=True, _reply_started=False)
check("talking on while she's still thinking restarts the request with the rest", calls == ["interrupt", "tts.stop", "ask"], str(calls))
calls = fake_app("no, look at the page I'm on", _busy=True, _reply_started=True)
check("talking while she's busy acting stops her at once", calls == ["interrupt", "tts.stop", "ask"], str(calls))
app_ = calls_app[0]
app_.stt = NS(transcribe=lambda audio: "on Overleaf")
app_._on_utterance(None)
check("everything said before Claude gets to it goes as one message, not one reply per piece",
      app_._pending == ["no, look at the page I'm on", "on Overleaf"] and app_._ask_queued)
asked = []
app_._ask = lambda text, shown=True: asked.append(text)
app_._ask_pending()
check("...joined up", asked == ["no, look at the page I'm on on Overleaf"] and app_._pending == [] and not app_._ask_queued, str(asked))
check("'no no no' stops her", wake.is_stop("No, no, no, no.") and wake.is_stop("stop stop") and not wake.is_stop("no I meant the other one"))
check("ordinary sentence endings aren't held back", not any(wake.trails_off(s) for s in (
    "look at the page I'm on", "turn it up", "thank you", "send it to me", "what are you up to")))
app_.brain.waiting = True
queued = []
app_.jobs = NS(put=queued.append)
app_._busy, app_._held = False, ""
app_._stop_waiting(app_._wait_token)
check("if the rest of a sentence never comes, she answers what she has", len(queued) == 1)
queued.clear()
app_._stop_waiting(app_._wait_token - 1)
check("...but not if more was said meanwhile", queued == [])
from winston.stt import tidy  # noqa: E402
check("a word Whisper loops on is cut back", tidy("No " + "no " * 300 + "listen") == "No No No listen", tidy("No " + "no " * 300 + "listen")[:40])
check("ordinary repeats are left alone", tidy("that that is it, no no") == "that that is it, no no")
calls = fake_app("", _barged=True)
check("cutting her off stops her for good, even if no words came through", "tts.stop" in calls and "tts.resume" not in calls, str(calls))
check("...and stops the rest of the reply arriving, so she doesn't start again", "interrupt" in calls, str(calls))
calls = fake_app("Okay, got it.", _barged=True, _busy=True)
check("'okay, got it' over her voice: quiet, and nothing sent to Claude", "tts.stop" in calls and "ask" not in calls, str(calls))
calls = fake_app("wait what about the second one", _barged=True)
check("a real question over her voice stops her and gets answered", "tts.stop" in calls and "ask" in calls and "tts.resume" not in calls, str(calls))
calls = fake_app("", _barged=True, cfg=Config(quiet_when_cut_off=False))
check("with the setting off, she carries on after a false alarm", "tts.resume" in calls, str(calls))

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

    # After acting, Claude is handed a screenshot without asking for one.
    b7, requests7 = make_brain([
        FakeStream("", [tool_use("a1", "left_click", {"coordinate": [1, 1]}, "computer"),
                        tool_use("a2", "type", {"text": "hi"}, "computer"),
                        tool_use("a3", "key", {"text": "Return"}, "computer")], "tool_use"),
        FakeStream("Done.", [text_block("Done.")], "end_turn"),
    ], tmp)
    b7.respond("search for hi", lambda s: None)
    res = requests7[1]["messages"][-1]["content"]
    check("three chained actions run in one turn", b7.computer.ran == ["left_click", "type", "key", "screenshot"])
    check("the last action's result carries the new screenshot",
          res[2]["content"][0]["type"] == "text" and res[2]["content"][1]["type"] == "image"
          and res[0]["content"] == "OK" and res[2]["toolset_name"] == "computer")
    b7.cfg.auto_screenshot = False
    b7.computer.ran.clear()
    steps = [FakeStream("", [tool_use("n1", "left_click", {}, "computer")], "tool_use"),
             FakeStream("Ok.", [text_block("Ok.")], "end_turn")]
    b7.client.beta.messages.stream = lambda **kw: steps.pop(0)
    b7.respond("click", lambda s: None)
    check("the automatic screenshot can be switched off", b7.computer.ran == ["left_click"])

    # Overheard chatter: Claude answers (ignore) and nothing is spoken.
    spoken.clear()
    b8, _ = make_brain([FakeStream("(ignore)", [text_block("(ignore)")], "end_turn")], tmp)
    b8.respond("pass the salt please", spoken.append)
    check("an (ignore) reply is not spoken and is flagged", spoken == [] and b8.ignored)
    b8.client.beta.messages.stream = lambda **kw: FakeStream("Sure thing.", [text_block("Sure thing.")], "end_turn")
    b8.respond("open notepad", spoken.append)
    check("the flag clears on the next real reply", spoken == ["Sure thing."] and not b8.ignored)
    check("low effort is the default", Config().claude_effort == "low")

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


def route(text, in_session=False, confirming=False, voice_confirm=True):
    stand_in = NS(cfg=Config(voice_confirm=voice_confirm), _confirming=confirming)
    return App._route(stand_in, text, in_session)[:2]


check("a wake utterance is sent to Claude", route("Hey Winston, open my calendar") == ("ask", "open my calendar"))
check("speech without the name is ignored when asleep", route("open my calendar") == ("ignore", ""))
check("in a conversation no name is needed", route("and tomorrow?", in_session=True) == ("ask", "and tomorrow?"))
check("'stop' works mid-conversation without the name", route("Stop.", in_session=True) == ("stop", "")
      and route("wait", in_session=True) == ("stop", "") and route("Winston, stop.") == ("stop", ""))
check("'that's all' ends the conversation", route("That's all.", in_session=True) == ("sleep", "")
      and route("thanks Winston", in_session=True) == ("sleep", ""))
check("the bare name asks for the request", route("Hey Winston.") == ("attention", ""))
check("during a confirmation, 'yes' answers it", route("Yes.", confirming=True) == ("yes", ""))
check("during a confirmation, 'Winston, no' answers it", route("Winston, no.", confirming=True) == ("no", ""))
check("during a confirmation, other speech does nothing", route("Hey Winston, open my calendar", confirming=True) == ("ignore", "")
      and route("yes I love this song", confirming=True) == ("ignore", ""))
check("spoken approval can be switched off", route("yes", confirming=True, voice_confirm=False) == ("ignore", ""))
check("unfinished sentences are recognised", wake.trails_off("could you open uh") and wake.trails_off("delete my college work from the")
      and wake.trails_off("open my calendar and") and wake.trails_off("so, like,"))
check("finished sentences are not held back", not wake.trails_off("open my Google Calendar")
      and not wake.trails_off("what time is it?") and not wake.trails_off("delete them all"))

# ---- cutting in while Winston is speaking (synthetic audio) ------------------------
print("barge-in")
import time as _time  # noqa: E402

import numpy as np  # noqa: E402

from winston.audio import FRAME, HandsFree  # noqa: E402

rng = np.random.default_rng(7)
events: list[str] = []
hf = HandsFree(on_utterance=lambda a: events.append(f"utterance {len(a) / 16000:.1f}s"),
               on_barge=lambda: events.append("barge"), on_discard=lambda: events.append("discard"),
               barge_ratio=1.6)


def feed(seconds: float, level: float, wobble: float = 0.0) -> None:
    """Feed noise at the given loudness, optionally swelling and fading like speech."""
    for i in range(int(seconds * 16000 / FRAME)):
        amp = level * (1 + wobble * np.sin(i / 4))
        hf._on_audio((rng.standard_normal(FRAME) * amp).astype(np.float32).reshape(-1, 1), FRAME, None, None)


feed(1.0, 0.002)                      # a quiet room
hf.set_echo(True)                     # Winston starts a reply...
feed(0.3, 0.002)                      # ...the voice is still being generated
hf.note_playback()
feed(3.0, 0.05, wobble=0.3)           # Winston's own voice arriving at the microphone
check("Winston's own voice does not interrupt her", events == [], str(events))
feed(0.4, 0.15)                       # the user talks over it, clearly louder
check("the user talking over her is detected within 0.4s", events == ["barge"], str(events))
feed(1.5, 0.12)                       # the user keeps talking (playback has paused)
feed(1.2, 0.002)                      # and stops
_time.sleep(0.2)
check("what the user said is captured as one utterance", len(events) == 2 and events[1].startswith("utterance"), str(events))

events.clear()
hf.set_echo(True)
hf.note_playback()
feed(1.0, 0.05, wobble=0.3)
feed(0.2, 0.11)                       # a brief loud noise (a door, a cough)
feed(1.0, 0.002)
_time.sleep(0.2)
check("a brief noise pauses, then is discarded", events == ["barge", "discard"], str(events))
hf.resume_echo()                      # Winston carries on
hf.note_playback()
feed(1.0, 0.05, wobble=0.3)
feed(0.3, 0.11)                       # the same loudness again
check("the same noise does not fool her twice", events == ["barge", "discard"], str(events))
hf.set_echo(False)
feed(0.5, 0.002)
events.clear()
feed(1.0, 0.05)                       # normal speech once Winston is silent
feed(1.2, 0.002)
_time.sleep(0.2)
check("normal listening works again afterwards", len(events) == 1 and events[0].startswith("utterance"), str(events))

# ---- usage and settings -----------------------------------------------------------
print("usage and settings")
import datetime  # noqa: E402
import json  # noqa: E402

usage.LOG_PATH = _scratch / "usage2.jsonl"
check("Opus 5.5 pricing: 1M in + 1M out = $24", abs(usage.cost_of("claude-opus-5-5", 1_000_000, 1_000_000, 0, 0) - 24) < 1e-9)
check("fast mode doubles it", abs(usage.cost_of("claude-opus-5-5", 1_000_000, 1_000_000, 0, 0, fast=True) - 48) < 1e-9)
check("cached input is far cheaper", usage.cost_of("claude-opus-5-5", 0, 0, 1_000_000, 0) == 0.20)
check("Sonnet 5.5 is not priced as Sonnet 5", abs(usage.cost_of("claude-sonnet-5-5", 0, 0, 1_000_000, 0) - 0.10) < 1e-9)
check("an unknown model has no price", usage.cost_of("some-future-model", 5, 5, 0, 0) is None)
usage.record("claude-opus-5-5", NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=5000, cache_creation_input_tokens=0))
usage.record("claude-haiku-5-5", NS(input_tokens=2000, output_tokens=100, cache_read_input_tokens=None, cache_creation_input_tokens=None))
usage.record("mystery-model", NS(input_tokens=10, output_tokens=10))
old = {"time": (datetime.datetime.now() - datetime.timedelta(days=30)).isoformat(), "model": "claude-opus-5-5",
       "input": 1_000_000, "output": 0, "cache_read": 0, "cache_write": 0, "cost": 4.0}
with usage.LOG_PATH.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(old) + "\n{broken line\n")
report = usage.summary()
today, week, ever = (report["periods"][k] for k in ("Today", "Last 7 days", "All time"))
check("today counts today's calls only", today["calls"] == 3 and week["calls"] == 3 and ever["calls"] == 4)
check("tokens in includes cached tokens", today["input"] == 1000 + 5000 + 2000 + 10)
expected = (1000 * 4 + 200 * 20 + 5000 * 0.2) / 1e6 + (2000 * 0.1 + 100 * 0.5) / 1e6
check("costs add up", abs(today["cost"] - expected) < 1e-9 and abs(ever["cost"] - expected - 4.0) < 1e-9, str(today))
check("unpriced calls are flagged, not counted as free", today["unpriced"] == 1)
check("usage is broken down by model", report["models"]["claude-opus-5-5"]["calls"] == 2
      and report["models"]["claude-haiku-5-5"]["calls"] == 1)

settings_ui.CONFIG_PATH.write_text(json.dumps({"_help": "x", "tts_speed": 1.3}), encoding="utf-8")
kept = settings_ui.save_overrides({"claude_model": "claude-sonnet-5-5", "claude_effort": "low", "tts_speed": 1.1})
check("only non-default settings are stored", kept == {"_help": "x", "claude_model": "claude-sonnet-5-5"}, str(kept))

with tempfile.TemporaryDirectory() as tmp:
    bh, reqs = make_brain([FakeStream("Hi.", [text_block("Hi.")], "end_turn")], tmp)
    bh.cfg.claude_model, bh.cfg.claude_fast = "claude-haiku-5-5", True
    bh.respond("hello", lambda s: None)
    kw = reqs[0]["kwargs"]
    check("Haiku is sent without fallback or fast mode", "fallbacks" not in kw and "speed" not in kw and "betas" not in kw)
    bo, reqs = make_brain([FakeStream("Hi.", [text_block("Hi.")], "end_turn")], tmp)
    bo.cfg.claude_fast = True
    bo.respond("hello", lambda s: None)
    kw = reqs[0]["kwargs"]
    check("Opus 5.5 gets fallback, and fast mode when switched on", kw.get("fallbacks") == "default" and kw.get("speed") == "fast")

# ---- the window's server ------------------------------------------------------------
print("window server")
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
from collections import deque  # noqa: E402

from winston import server as server_module  # noqa: E402
from winston.config import Config as _Config  # noqa: E402

usage.LOG_PATH = _scratch / "usage3.jsonl"
usage.record("claude-opus-5-5", NS(input_tokens=1000, output_tokens=100))
days = usage.daily(14)
check("daily usage covers 14 days and ends today", len(days) == 14 and days[-1]["calls"] == 1 and days[0]["calls"] == 0)

good = settings_ui.validate({"conversation_seconds": "60", "barge_in": False, "tts_speed": 1.2, "hotkey_dictate": "x"})
check("settings are tidied, and ones the window doesn't show are dropped",
      good == {"conversation_seconds": 60, "barge_in": False, "tts_speed": 1.2}, str(good))
for bad in ({"conversation_seconds": "lots"}, {"barge_ratio": 99}, {"wake_word": "  "}, {"claude_effort": "extreme"},
            {"barge_in": "yes"}, {"tts_speed": float("nan")}):
    try:
        settings_ui.validate(bad)
        check(f"bad setting {bad} is refused", False)
    except ValueError:
        check(f"bad setting {list(bad)[0]} is refused", True)

calls = []
fake_app = NS(
    name="Winston", cfg=_Config(), overlay=NS(state=("idle", "")), tts=None, stt=NS(device="cpu"),
    handsfree=NS(active=False), _in_session=lambda when: False, activity=deque([{"who": "you", "text": "<b>hi</b>", "time": 1.0}]),
    jobs=NS(put=lambda job: calls.append("mic")), _toggle_listening=None, _new_chat=lambda: calls.append("new_chat"),
    stop_everything=lambda: calls.append("stop"), restart=lambda reopen_window=False: calls.append("restart"),
    quit=lambda: calls.append("quit"), workspace_path=lambda: _scratch)
srv = server_module.WindowServer(fake_app)
base = f"http://127.0.0.1:{srv.port}"


def call(path, token=None, body=None, host=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Winston-Token"] = token
    if host:
        headers["Host"] = host
    request = urllib.request.Request(base + path, headers=headers, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


check("the server listens on this PC only", srv.httpd.server_address[0] == "127.0.0.1")
check("the page needs the token in its address", call(f"/app/{srv.token}/")[0] == 200 and call("/app/wrong/")[0] == 403)
check("reading state without the token is refused", call("/api/state")[0] == 403 and call("/api/state", "wrong")[0] == 403)
check("actions without the token are refused", call("/api/action", None, {"name": "quit"})[0] == 403 and calls == [])
check("a request arriving under another site's name is refused", call("/api/state", srv.token, host="evil.example")[0] == 403)
code, raw = call("/api/state", srv.token)
state = json.loads(raw)
check("state reports model, usage, settings and conversation", code == 200 and state["model"]["id"] == "claude-opus-5-5"
      and len(state["usage"]["daily"]) == 14 and state["settings"]["wake_word"] == "Winston" and state["activity"][0]["text"] == "<b>hi</b>")
check("state tells the page when the window was summoned, so it can replay its opening", state["focus"] == srv.focus_requests)
check("state never includes the API key", b"sk-ant" not in raw and b"ANTHROPIC_API_KEY" not in raw)
code, raw = call("/api/save", srv.token, {"values": {"conversation_seconds": "lots"}})
check("a bad value is reported and nothing is saved", json.loads(raw)["ok"] is False)
settings_ui.CONFIG_PATH.write_text("{}", encoding="utf-8")
code, raw = call("/api/save", srv.token, {"values": {"conversation_seconds": 60, "claude_effort": "low"}})
check("saving writes only what differs from the defaults", json.loads(raw)["ok"] is True
      and json.loads(settings_ui.CONFIG_PATH.read_text(encoding="utf-8")) == {"conversation_seconds": 60})
call("/api/action", srv.token, {"name": "new_chat"})
call("/api/action", srv.token, {"name": "stop"})
check("window buttons reach the app", calls == ["new_chat", "stop"] and len(fake_app.activity) == 0, str(calls))
check("an unknown action is refused", json.loads(call("/api/action", srv.token, {"name": "format_disk"})[1])["ok"] is False)
page_html = (Path(server_module.UI_FILE)).read_text(encoding="utf-8")
check("the page loads nothing from the internet", "https://" not in page_html and "http://www.w3.org/2000/svg" in page_html
      and page_html.count("http://") == 1)
srv.httpd.shutdown()

print("opening the window by voice")
for said in ("open your settings", "Show me the Winston app.", "pull up my usage", "can you open the Winston UI",
             "open up your window please", "bring up Winston's dashboard"):
    check(f"'{said}' opens the window", wake.wants_window(said))
for said in ("open Windows settings", "open my Google Calendar", "open the settings app", "show me the weather",
             "what is your usage policy", "open YouTube and show me your favourite video about usage of app windows today ok"):
    check(f"'{said[:40]}' goes to Claude", not wake.wants_window(said))

# ---- Windows and Mac differences ------------------------------------------------------
print("this computer")
check("hotkeys are labelled the way this keyboard labels them",
      system.key_label("ctrl+alt+s") == ("ctrl+option+s" if system.MAC else "ctrl+alt+s")
      and system.key_label("ctrl+win") == ("ctrl+cmd" if system.MAC else "ctrl+win"))
check("paste and copy use this computer's shortcut", system.PASTE[0] == ("command" if system.MAC else "ctrl")
      and system.COPY == (system.PASTE[0], "c"))
from winston import hotkeys as hotkeys_module, inject as inject_module  # noqa: E402

pressed: list[str] = []
hk = hotkeys_module.Hotkeys(hold={}, tap={"ctrl+alt+s": lambda: pressed.append("settings")}, on_escape=lambda: pressed.append("esc"))
K = hotkeys_module.keyboard
letter_s = K.KeyCode.from_vk(1 if system.MAC else 83, char="ß" if system.MAC else None)  # Option+S types ß on a Mac
for key in (K.Key.ctrl_l, K.Key.alt_l, letter_s):
    hk._press(key)
for key in (letter_s, K.Key.alt_l, K.Key.ctrl_l):
    hk._release(key)
check("a tap hotkey fires from real key presses", pressed == ["settings"], str(pressed))
if system.MAC:
    inject_module.mark_synthetic(0.5)
    hk._press(K.Key.esc)
    check("keys Winston presses itself don't trigger Esc", pressed == ["settings"], str(pressed))
    inject_module.synthetic_until = 0.0
hk._press(K.Key.esc)
check("Esc from the user stops everything", pressed == ["settings", "esc"], str(pressed))

if not system.WINDOWS:  # on Windows the copy of Winston in use would hold the lock, so this runs on Mac only
    import threading as _threading  # noqa: E402

    system._LOCK_FILE, system._SOCKET_FILE = _scratch / "w.lock", _scratch / "w.sock"
    check("the first copy starts", system.claim_single_instance())
    held = system._lock
    check("a second copy is turned away", not system.claim_single_instance() and system._lock is held)
    shown = _threading.Event()
    check("with no window listener yet, a second launch can't raise the window", not system.ask_running_copy_to_show_window())
    system.listen_for_show_requests(shown.set)
    check("a second launch asks the first to show its window", system.ask_running_copy_to_show_window() and shown.wait(3))
    check("only this user can ask", (system._SOCKET_FILE.stat().st_mode & 0o077) == 0)
    system.release_single_instance()
    check("after quitting, a new copy can start", system.claim_single_instance())
    system.release_single_instance()

print(f"\n{passed} checks passed")
