"""Winston: voice in, Claude in the middle, voice out."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

import numpy as np

from . import config as config_module
from . import inject, system, wake
from .config import ROOT
from .audio import HandsFree, Recorder
from .brain import Brain
from .hotkeys import Hotkeys
from .overlay import Overlay
from .stt import Transcriber
from .tts import Speaker


# Sent to Claude when it waited for the rest of a sentence and none came.
NOTHING_MORE = "(The user has stopped talking. Act on your best reading of what they said, or ask one short question.)"


class App:
    def __init__(self):
        self.cfg = config_module.load()
        self.overlay = Overlay()
        self.overlay.voice_hint = self.cfg.voice_confirm
        self._window_lock = threading.RLock()
        self.jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self.brain: Brain | None = None
        self.activity: deque = deque(maxlen=40)  # the conversation, as shown in the window
        self.server = None
        self._window = None
        self.tray = None

        self.overlay.set("thinking", "Loading speech models (first run downloads them)...")
        self.stt: Transcriber | None = None
        self.tts: Speaker | None = None
        self.recorder = Recorder(self.cfg.input_device)
        self.name = self.cfg.wake_word.strip().capitalize() or "Winston"
        self._speech_started = 0.0   # when the utterance being captured began
        self._session_until = 0.0    # the conversation is open until then: no wake word needed
        self._busy = False           # Claude is working on a request
        self._session_pill = False   # the "listening" pill is showing
        self._confirming = False     # an Allow/Deny dialog is open
        self._barged = False         # the user cut in and speech is paused, waiting to hear what they said
        self._reply_started = False  # Claude has said something or started acting on the current request
        self._pending: list[str] = []    # what the user has said that Claude hasn't been sent yet
        self._pending_lock = threading.Lock()
        self._ask_queued = False
        self._wait_token = 0
        self._false_barges = 0       # times this reply was paused by something that wasn't the user
        self._held = ""              # an unfinished request, waiting for the rest of the sentence
        self._held_token = 0
        self.handsfree = HandsFree(
            self._on_utterance, on_speech_start=self._on_speech_start,
            silence_ms=self.cfg.silence_ms, device=self.cfg.input_device,
            on_barge=self._on_barge, on_discard=self._on_discard, barge_ratio=self.cfg.barge_ratio,
        )
        self.hotkeys = Hotkeys(
            hold={
                self.cfg.hotkey_dictate: (self._start_recording, lambda: self._finish_recording("dictate"), self._cancel_recording),
                self.cfg.hotkey_assistant: (self._start_recording, lambda: self._finish_recording("assistant"), self._cancel_recording),
            },
            tap={
                self.cfg.hotkey_read_selection: lambda: self.jobs.put(self._read_selection),
                self.cfg.hotkey_listen: lambda: self.jobs.put(self._toggle_listening),
                self.cfg.hotkey_new_chat: self._new_chat,
                self.cfg.hotkey_settings: self.open_settings,
            },
            on_escape=self._escape,
        )

    # ---- lifecycle -------------------------------------------------------

    def run(self) -> None:
        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._session_watch, daemon=True).start()
        self.jobs.put(self._load_models)
        self.overlay.run()  # blocks on the main thread until the window closes

    def _load_models(self) -> None:
        self.stt = Transcriber(self.cfg)
        self.tts = Speaker(self.cfg)
        self.tts.on_state = self._on_speaking
        self.tts.on_playback = self.handsfree.note_playback
        try:
            self.brain = Brain(self.cfg, confirm=self._confirm,
                               on_status=self._on_status, on_quiet=self._note)
        except Exception as exc:  # most often: no API key yet
            print(f"[brain] Claude is not connected: {exc}")
        self.hotkeys.start()
        if self.cfg.listen_on_start:
            self.handsfree.start()
        print(f"[ready] speech-to-text on {self.stt.device}. "
              f"Say 'Hey {self.name}, ...' (microphone {'on' if self.handsfree.active else 'off'}; "
              f"{self.cfg.hotkey_listen} toggles it). "
              f"Hold {self.cfg.hotkey_assistant} to talk, {self.cfg.hotkey_dictate} to dictate, "
              f"{self.cfg.hotkey_read_selection} to read the selection aloud, Esc to stop.")
        try:
            from . import tray
            self.tray = tray.start(self)
        except Exception as exc:
            print(f"[tray] no tray icon: {exc!r}")
        self._idle(f'Ready. Say "Hey {self.name}"' if self.handsfree.active else "Ready")
        system.listen_for_show_requests(self.open_settings)
        if "--window" in sys.argv:
            self.open_settings()

    # ---- the app window ----------------------------------------------------

    def open_settings(self) -> None:
        """Open the Winston window, or bring it forward if it is open. Safe to call from any thread."""
        with self._window_lock:
            self.window_server()
            if self._window is not None and self._window.poll() is None:
                self.server.focus_requests += 1  # the window watches this number and comes forward
                return
            try:
                self._window = subprocess.Popen(
                    [sys.executable, "-m", "winston.window", self.server.url, self.server.token], cwd=ROOT,
                    creationflags=system.NO_WINDOW)
            except Exception as exc:
                print(f"[window] could not open: {exc!r}")

    def window_server(self):
        """The local server behind the window (and, on a Mac, the menu bar icon). Started on first use."""
        with self._window_lock:
            if self.server is None:
                from .server import WindowServer
                self.server = WindowServer(self)
            return self.server

    def stop_everything(self) -> None:
        self._escape()

    def workspace_path(self) -> Path:
        path = Path(self.cfg.workspace).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def quit(self) -> None:
        self._shutdown()
        os._exit(0)

    def restart(self, reopen_window: bool = False) -> None:
        """Start a fresh copy (picking up new settings) and exit this one."""
        self._shutdown()
        system.release_single_instance()
        subprocess.Popen([sys.executable, "-m", "winston"] + (["--window"] if reopen_window else []), cwd=ROOT)
        os._exit(0)

    def _shutdown(self) -> None:
        if self.brain:
            self.brain.interrupt()
        if self.tts:
            self.tts.stop()
        self.handsfree.stop()
        if self._window is not None and self._window.poll() is None:
            self._window.terminate()
        if self.tray is not None:
            try:
                self.tray.stop()  # otherwise a dead icon lingers by the clock
            except Exception:
                pass

    def _worker(self) -> None:
        while True:
            job = self.jobs.get()
            try:
                job()
            except Exception as exc:
                print(f"[error] {exc!r}")
                self.overlay.set("error", f"Error: {exc}")
                time.sleep(2)
                self._idle()

    def _idle(self, text: str = "") -> None:
        if self._in_session(time.monotonic()) and self.handsfree.active:
            self._session_pill = True
            self.overlay.set("handsfree", text or "Listening. Just talk.")
        else:
            self._session_pill = False
            self.overlay.set("idle", text)  # hides itself; nothing on screen while waiting for the wake word

    # ---- conversation session ----------------------------------------------

    def _in_session(self, when: float) -> bool:
        """During a conversation the user just talks; outside one, they must say the name.
        Once a video or song Winston put on is playing, the name is needed again: otherwise the
        video's own voices would be taken for the user."""
        if self.brain is not None and self.brain.media_started:
            return False
        return self._busy or when <= self._session_until

    def _open_session(self) -> None:
        if self.brain is not None and self.brain.media_started:
            # Something Winston put on is playing: its sound must not be taken for the user talking.
            self._session_until = 0.0
            return
        self._session_until = time.monotonic() + self.cfg.conversation_seconds

    def _session_watch(self) -> None:
        """Take the "listening" pill down when the conversation times out."""
        while True:
            time.sleep(0.5)
            if (self._session_pill and not self._in_session(time.monotonic())
                    and not self.handsfree.in_speech and not (self.tts and self.tts.speaking)):
                self._session_pill = False
                self.overlay.set("idle", f'Say "Hey {self.name}" when you need me')

    # ---- push to talk ----------------------------------------------------

    def _start_recording(self) -> None:
        if self.tts:
            self.tts.stop()  # pressing the key interrupts the assistant
        self.handsfree.muted = True
        self.recorder.start()
        self.overlay.set("listening", "Listening...")

    def _cancel_recording(self) -> None:
        self.recorder.stop()
        self.handsfree.muted = False
        self._idle()

    def _finish_recording(self, mode: str) -> None:
        audio = self.recorder.stop()
        self.handsfree.muted = False
        if mode == "assistant" and self.brain:
            self.brain.interrupt()  # a new request replaces whatever Claude was doing
        self.jobs.put(lambda: self._handle_audio(audio, mode))

    def _handle_audio(self, audio: np.ndarray, mode: str) -> None:
        self.overlay.set("transcribing", "Transcribing...")
        text = self.stt.transcribe(audio)
        if not text:
            self._idle("Didn't catch that")
            return
        print(f"[{mode}] {text}")
        if mode == "dictate":
            self._wait_for_keys_up()
            inject.type_text(text + (" " if self.cfg.dictate_trailing_space else ""))
            self._idle(text)
        else:
            self._ask(text)

    # ---- assistant -------------------------------------------------------

    def _ask(self, text: str, shown: bool = True) -> None:
        if wake.wants_window(text, self.name):  # no need to ask Claude for this one
            self.open_settings()
            self._say("Here you are.")
            if not self.tts.speaking:
                self._idle()
            return
        if self.brain is None:
            self.overlay.set("speaking", f"You: {text}")
            self._say("I heard you, but Claude isn't connected yet. Add your API key to the dot env file and restart me.")
            return
        self.overlay.set("thinking", f"You: {text}")
        self._busy = True
        self._reply_started = False
        mine = {"who": "you", "text": text, "time": time.time()}
        if shown:
            self.activity.append(mine)
        try:
            self.brain.respond(text, self._say)
        finally:
            self._busy = False
            if not self.brain.ignored:  # overheard chatter must not keep the conversation open forever
                self._open_session()
            elif mine in self.activity:
                self.activity.remove(mine)
        if self.brain.waiting:
            # Claude thinks the sentence isn't finished. If the rest doesn't come, it must not wait forever.
            print("[assistant] (waiting for the rest of the sentence)")
            self._wait_token += 1
            timer = threading.Timer(self.cfg.trail_off_seconds + 1.0, self._stop_waiting, args=(self._wait_token,))
            timer.daemon = True
            timer.start()
        if not self.tts.speaking:
            self._idle()

    def _stop_waiting(self, token: int) -> None:
        """Claude waited for the rest of a sentence that never came: have it answer what it has."""
        if token != self._wait_token or self._busy or self.handsfree.in_speech or self._pending or self._held:
            return
        if self.brain is not None and self.brain.waiting:
            self.jobs.put(lambda: self._ask(NOTHING_MORE, shown=False))

    def _confirm(self, title: str, detail: str) -> bool:
        """Claude wants to do something that needs the user's OK. Blocks until they answer."""
        self._say(title)
        self._confirming = True
        try:
            allowed = self.overlay.ask(title, detail)
        finally:
            self._confirming = False
        print(f"[confirm] {title!r} -> {'allowed' if allowed else 'denied'}")
        return allowed

    def _new_chat(self) -> None:
        if self.brain:
            self.brain.interrupt()
            self.jobs.put(lambda: (self.brain.reset(), self._idle("Started a new conversation")))

    def _say(self, text: str) -> None:
        self._reply_started = True
        print(f"[assistant] {text}")
        self.activity.append({"who": "winston", "text": text, "time": time.time()})
        if self.cfg.speak_replies and self.tts:
            self.tts.say(text)

    def _on_status(self, text: str) -> None:
        if text != "Thinking...":  # a tool is running: Claude has started acting
            self._reply_started = True
        self.overlay.set("thinking", text)

    def _note(self, text: str) -> None:
        """Part of a reply that is shown in the window but not spoken (media is playing)."""
        print(f"[assistant, not spoken] {text}")
        self.activity.append({"who": "winston", "text": text, "time": time.time()})

    def _on_speaking(self, speaking: bool) -> None:
        # With barge-in the mic stays open and listens for the user talking over the voice;
        # without it, the mic is closed so Winston doesn't hear itself.
        self.handsfree.muted = (speaking and not self.cfg.barge_in) or self.recorder.active
        self.handsfree.set_echo(speaking)
        self._false_barges = 0
        if speaking:
            self.overlay.set("speaking", "Speaking... (just talk to cut in)" if self.cfg.barge_in
                             else "Speaking... (Esc to stop)")
        else:
            self._barged = False
            self._open_session()
            self._idle()

    # ---- other actions ---------------------------------------------------

    def _read_selection(self) -> None:
        self._wait_for_keys_up()
        text = inject.selected_text()
        if text:
            self.tts.stop()
            self.tts.say(text)
        else:
            self._idle("Nothing is selected")

    # ---- listening -----------------------------------------------------------

    def _toggle_listening(self) -> None:
        if self.handsfree.active:
            self.handsfree.stop()
            self._session_until = 0.0
            self._resume_speech()
            self._session_pill = False
            self.overlay.set("idle", "Microphone off")
        else:
            self.handsfree.start()
            self._idle(f'Listening for "Hey {self.name}"')

    def _on_speech_start(self) -> None:
        self._speech_started = time.monotonic()
        if self._in_session(self._speech_started):
            self.overlay.set("listening", "Listening...")

    def _on_barge(self) -> None:
        """The user started talking while Winston was speaking: go quiet and hear them out."""
        print("[barge] you talked over her: paused to listen")
        self._barged = True
        self._speech_started = time.monotonic()
        self.tts.pause()
        self.overlay.set("listening", "Listening...")

    def _on_discard(self) -> None:
        """A noise looked like speech but wasn't. If it paused Winston, carry on talking."""
        if self._barged:
            print("[barge] too short to be speech: carrying on")
        self._resume_speech()
        if not self.tts.speaking:
            self._idle()

    def _go_quiet(self) -> None:
        self._barged = False
        if self.brain is not None:
            self.brain.interrupt()  # otherwise the rest of the reply keeps arriving and she starts again
        self.tts.stop()
        self._open_session()
        self._idle()

    def _resume_speech(self) -> None:
        self._barged = False
        if self.tts and self.tts.paused:
            self._false_barges += 1
            if self._false_barges >= 4:
                self.handsfree.muted = True  # the room is fooling us: stop listening until this reply ends
            self.handsfree.resume_echo()
            self.tts.resume()
            self.overlay.set("speaking", "Speaking... (just talk to cut in)")

    def _on_utterance(self, audio: np.ndarray) -> None:
        """Someone near the microphone said something. Runs on its own thread, not the job
        worker, so "stop" is heard even while Claude is busy with a long task."""
        started, barged = self._speech_started, self._barged
        was_in_session = self._in_session(started) or barged
        text = self.stt.transcribe(audio)
        action, command, addressed = self._route(text, in_session=was_in_session)
        if action == "ignore":
            if barged and self.cfg.quiet_when_cut_off:
                self._go_quiet()  # they talked over her, even if it didn't come out as words: stay quiet
            else:
                self._resume_speech()  # a background voice: finish the sentence
                if not self.tts.speaking:
                    self._idle()
            return
        if barged and action == "ask" and self.cfg.quiet_when_cut_off and wake.is_ack(command):
            action = "stop"  # "okay, got it" said over her: stop talking, nothing to answer
        print(f"[heard] {text!r} -> {action}")
        self._barged = False
        if addressed and self.brain is not None:
            self.brain.media_started = False  # they said the name: the conversation is back on
        if action in ("yes", "no"):
            self.tts.stop()
            self.overlay.answer(action == "yes")
        elif action == "stop":
            self._held = ""
            self._escape()
            self._open_session()
            self._idle("Stopped")
        elif action == "sleep":
            self._held = ""
            self.tts.stop()
            self._session_until = 0.0
            self._session_pill = False
            self.overlay.set("idle", f'Okay. Say "Hey {self.name}" when you need me')
        elif action == "attention":  # just the name: wait for the request
            self.tts.stop()
            self._chime()
            self._open_session()
            self.overlay.set("listening", "Yes?")
        else:
            if not was_in_session:
                self._chime()  # confirm the wake-up; no beeps once the conversation is flowing
            if self._held:
                command, self._held = f"{self._held} {command}", ""
            self._held_token += 1
            self._wait_token += 1  # the rest of the sentence arrived
            if wake.trails_off(command):
                # "Could you open, uh..." - don't jump in; wait for the rest of the sentence.
                self._held = command
                self._open_session()
                self.overlay.set("listening", f"{command} ...")
                timer = threading.Timer(self.cfg.trail_off_seconds, self._flush_held, args=(self._held_token,))
                timer.daemon = True
                timer.start()
                return
            self._dispatch(command)

    def _flush_held(self, token: int) -> None:
        """The rest of the sentence never came: go with what we have."""
        if token != self._held_token or not self._held:
            return
        if self.handsfree.in_speech:  # they are talking right now; that utterance will pick it up
            return
        command, self._held = self._held, ""
        self._dispatch(command)

    def _dispatch(self, command: str) -> None:
        """Send what the user said to Claude. Whatever Winston is saying or doing stops: the user
        talking always comes first. Everything said before Claude gets to it goes as one message,
        and Claude's history joins it to the request it interrupted, so nothing is answered twice."""
        with self._pending_lock:
            self._pending.append(command)
            queue_it = not self._ask_queued
            self._ask_queued = True
        if self.brain:
            self.brain.interrupt()
        self.tts.stop()
        self.overlay.set("thinking", f"You: {command}")
        if queue_it:
            self.jobs.put(self._ask_pending)

    def _ask_pending(self) -> None:
        with self._pending_lock:
            text = " ".join(self._pending)
            self._pending.clear()
            self._ask_queued = False
        if text:
            self._ask(text)

    def _route(self, text: str, in_session: bool) -> tuple[str, str, bool]:
        """Decide what a transcribed utterance means: (action, command, said the name)."""
        if not text:
            return "ignore", "", False
        command = wake.extract_command(text, self.cfg.wake_word)
        addressed = command is not None
        if self._confirming:
            if not self.cfg.voice_confirm:
                return "ignore", "", addressed
            answer = wake.yes_or_no(text if command is None else command)
            return (answer, "", addressed) if answer else ("ignore", "", addressed)
        if command is None:
            if not in_session:
                return "ignore", "", False  # not addressed to the assistant: never leaves this PC
            command = text.strip()
        if wake.is_stop(command):
            return "stop", "", addressed
        if wake.is_goodbye(command):
            return "sleep", "", addressed
        return ("ask", command, addressed) if command else ("attention", "", addressed)

    @staticmethod
    def _chime() -> None:
        system.chime()

    def _escape(self) -> None:
        if self.brain:
            self.brain.interrupt()
        self._barged = False
        if self.tts and (self.tts.speaking or self.tts.paused):
            self.tts.stop()
        if self.recorder.active:
            self._cancel_recording()

    def _wait_for_keys_up(self) -> None:
        """Synthetic Ctrl+V/Ctrl+C go wrong while the user still holds a modifier."""
        deadline = time.monotonic() + 1.5
        while self.hotkeys.modifiers_down() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.05)


def selftest() -> int:
    """Speak sentences into memory, transcribe them back, and run wake word detection on the
    result. Needs no mic or speakers."""
    cfg = config_module.load()
    name = cfg.wake_word.strip().capitalize()
    cases = [  # (spoken, expected command; None = must be ignored)
        (f"Hey {name}, open my Google Calendar.", "open my google calendar"),
        (f"{name}, what time is it?", "what time is it"),
        ("I think the weather is nice today.", None),
        (f"I was talking to {name} about it yesterday.", None),
    ]
    print("[selftest] loading speech models...")
    speaker = Speaker(cfg)
    stt = Transcriber(cfg)

    def norm(s: str) -> str:
        return "".join(c for c in s.lower() if c.isalnum() or c == " ").strip()

    failures = 0
    for spoken, expected in cases:
        samples, rate = speaker.synthesize(spoken)
        samples = np.asarray(samples, dtype=np.float32)
        audio = np.interp(np.arange(0, len(samples), rate / 16000), np.arange(len(samples)), samples).astype(np.float32)
        start = time.monotonic()
        heard = stt.transcribe(audio)
        took = time.monotonic() - start
        command = wake.extract_command(heard, cfg.wake_word)
        ok = (command is None) if expected is None else (command is not None and norm(command) == expected)
        failures += not ok
        print(f"[selftest] {'PASS' if ok else 'FAIL'} said {spoken!r} -> heard {heard!r} ({took:.1f}s on {stt.device}) -> command {command!r}")
    print("[selftest] PASS" if not failures else f"[selftest] {failures} FAILED")
    return 1 if failures else 0


def main() -> None:
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    system.use_real_pixels()
    if sys.stdout is None:  # started from the shortcut, with no console: keep a log file instead
        log = open(ROOT / "winston.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
        print(f"\n--- started {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
    if not system.claim_single_instance():
        if system.ask_running_copy_to_show_window():
            print("Winston is already running; asked it to show its window.")
            sys.exit(0)
        system.alert("Winston is already running, and that copy can't be asked to show its window.\n\n"
                     "Quit it first, then start Winston again.")
        sys.exit(1)
    config_module.load_env()
    config_module.write_default()
    App().run()
