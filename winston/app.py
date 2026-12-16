"""Winston: voice in, Claude in the middle, voice out."""
from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Callable

import numpy as np

from . import config as config_module
from . import inject, wake
from .audio import HandsFree, Recorder
from .brain import Brain
from .hotkeys import Hotkeys
from .overlay import Overlay
from .stt import Transcriber
from .tts import Speaker


class App:
    def __init__(self):
        self.cfg = config_module.load()
        self.overlay = Overlay()
        self.jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self.brain: Brain | None = None

        self.overlay.set("thinking", "Loading speech models (first run downloads them)...")
        self.stt: Transcriber | None = None
        self.tts: Speaker | None = None
        self.recorder = Recorder(self.cfg.input_device)
        self.name = self.cfg.wake_word.strip().capitalize() or "Winston"
        self._speech_started = 0.0   # when the utterance being captured began
        self._followup_until = 0.0   # until then, replies need no wake word
        self._confirming = False     # an Allow/Deny dialog is open
        self.handsfree = HandsFree(
            self._on_utterance, on_speech_start=self._on_speech_start,
            silence_ms=self.cfg.silence_ms, device=self.cfg.input_device,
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
            },
            on_escape=self._escape,
        )

    # ---- lifecycle -------------------------------------------------------

    def run(self) -> None:
        threading.Thread(target=self._worker, daemon=True).start()
        self.jobs.put(self._load_models)
        self.overlay.run()  # blocks on the main thread until the window closes

    def _load_models(self) -> None:
        self.stt = Transcriber(self.cfg)
        self.tts = Speaker(self.cfg)
        self.tts.on_state = self._on_speaking
        try:
            self.brain = Brain(self.cfg, confirm=self._confirm,
                               on_status=lambda text: self.overlay.set("thinking", text))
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
        self._idle(f'Ready. Say "Hey {self.name}"' if self.handsfree.active else "Ready")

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
        self.overlay.set("idle", text)  # the pill hides itself; no badge while waiting for the wake word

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

    def _ask(self, text: str) -> None:
        if self.brain is None:
            self.overlay.set("speaking", f"You: {text}")
            self._say("I heard you, but Claude isn't connected yet. Add your API key to the dot env file and restart me.")
            return
        self.overlay.set("thinking", f"You: {text}")
        self.brain.respond(text, self._say)
        if not self.tts.speaking:
            self._idle()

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
        print(f"[assistant] {text}")
        if self.cfg.speak_replies and self.tts:
            self.tts.say(text)

    def _on_speaking(self, speaking: bool) -> None:
        # Don't listen to our own voice through the speakers (unless the user wears headphones).
        self.handsfree.muted = (speaking and not self.cfg.barge_in) or self.recorder.active
        if speaking:
            self.overlay.set("speaking", "Speaking... (Esc to stop)")
        else:
            self._followup_until = time.monotonic() + self.cfg.followup_seconds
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

    # ---- wake word ---------------------------------------------------------

    def _toggle_listening(self) -> None:
        if self.handsfree.active:
            self.handsfree.stop()
            self.overlay.set("idle", "Microphone off")
        else:
            self.handsfree.start()
            self._idle(f'Listening for "Hey {self.name}"')

    def _on_speech_start(self) -> None:
        self._speech_started = time.monotonic()
        if self._speech_started <= self._followup_until:
            self.overlay.set("listening", "Listening...")

    def _on_utterance(self, audio: np.ndarray) -> None:
        """Someone near the microphone said something. Runs on its own thread, not the job
        worker, so "stop" is heard even while Claude is busy with a long task."""
        started = self._speech_started
        text = self.stt.transcribe(audio)
        action, command = self._route(text, in_followup=started <= self._followup_until)
        if action == "ignore":
            if started <= self._followup_until:
                self._idle()
            return
        print(f"[heard] {text!r} -> {action}")
        if action in ("yes", "no"):
            self.overlay.answer(action == "yes")
        elif action == "stop":
            self._escape()
            self._idle("Stopped")
        elif action == "attention":  # just the name: wait for the request
            self._chime()
            self._followup_until = time.monotonic() + self.cfg.followup_seconds
            self.overlay.set("listening", "Yes?")
        else:
            self._chime()
            if self.brain:
                self.brain.interrupt()  # a new request replaces whatever Claude was doing
            self.tts.stop()
            self.overlay.set("thinking", f"You: {command}")
            self.jobs.put(lambda: self._ask(command))

    def _route(self, text: str, in_followup: bool) -> tuple[str, str]:
        """Decide what a transcribed utterance means: (action, command)."""
        if not text:
            return "ignore", ""
        command = wake.extract_command(text, self.cfg.wake_word)
        if self._confirming:
            if not self.cfg.voice_confirm:
                return "ignore", ""
            answer = wake.yes_or_no(text if command is None else command)
            return (answer, "") if answer else ("ignore", "")
        if command is None:
            if not in_followup:
                return "ignore", ""  # not addressed to the assistant: never leaves this PC
            command = text.strip()
        if wake.is_stop(command):
            return "stop", ""
        return ("ask", command) if command else ("attention", "")

    @staticmethod
    def _chime() -> None:
        def beep() -> None:
            try:
                import winsound
                winsound.Beep(880, 70)
            except Exception:
                pass
        threading.Thread(target=beep, daemon=True).start()

    def _escape(self) -> None:
        if self.brain:
            self.brain.interrupt()
        if self.tts and self.tts.speaking:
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
    try:  # make screenshots and mouse coordinates use real pixels on scaled displays
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    # Two copies would both hear the microphone and both answer. Allow only one.
    import ctypes
    _single_instance = ctypes.windll.kernel32.CreateMutexW(None, False, "WinstonVoiceAssistant")  # noqa: F841
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        print("Winston is already running. Close the other window first (or press Ctrl+C in it), then start again.")
        sys.exit(1)
    config_module.load_env()
    config_module.write_default()
    App().run()
