"""Opendive Claude: voice in, Claude in the middle, voice out."""
from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Callable

import numpy as np

from . import config as config_module
from . import inject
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
        self.handsfree = HandsFree(
            self._on_handsfree_utterance,
            on_speech_start=lambda: self.overlay.set("listening", "Listening..."),
            silence_ms=self.cfg.handsfree_silence_ms, device=self.cfg.input_device,
        )
        self.hotkeys = Hotkeys(
            hold={
                self.cfg.hotkey_dictate: (self._start_recording, lambda: self._finish_recording("dictate"), self._cancel_recording),
                self.cfg.hotkey_assistant: (self._start_recording, lambda: self._finish_recording("assistant"), self._cancel_recording),
            },
            tap={
                self.cfg.hotkey_read_selection: lambda: self.jobs.put(self._read_selection),
                self.cfg.hotkey_handsfree: lambda: self.jobs.put(self._toggle_handsfree),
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
        print(f"[ready] speech-to-text on {self.stt.device}. "
              f"Hold {self.cfg.hotkey_dictate} to dictate, {self.cfg.hotkey_assistant} to talk to the assistant, "
              f"{self.cfg.hotkey_read_selection} to read the selection aloud, "
              f"{self.cfg.hotkey_handsfree} for hands-free, Esc to stop.")
        self._idle("Ready")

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
        if self.handsfree.active:
            self.overlay.set("handsfree", text or "Hands-free: listening for you")
        else:
            self.overlay.set("idle", text)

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
            inject.type_text(text + (" " if self.cfg.dictate_trailing_space else ""),
                             press_enter=self.cfg.handsfree_send_enter and self.handsfree.active)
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
        allowed = self.overlay.ask(title, detail)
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
        self.handsfree.muted = speaking or self.recorder.active  # don't listen to our own voice
        if speaking:
            self.overlay.set("speaking", "Speaking... (Esc to stop)")
        else:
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

    def _toggle_handsfree(self) -> None:
        if self.handsfree.active:
            self.handsfree.stop()
            self.overlay.set("idle", "Hands-free off")
        else:
            self.handsfree.start()
            self._idle("Hands-free on: just talk")

    def _on_handsfree_utterance(self, audio: np.ndarray) -> None:
        target = self.cfg.handsfree_target
        if target == "assistant" and self.brain is None:
            target = "dictate"  # nothing to talk to yet, so type what was said
        self.jobs.put(lambda: self._handle_audio(audio, target))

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
    """Speak a sentence into memory, transcribe it back, and compare. Needs no mic or speakers."""
    cfg = config_module.load()
    phrase = "Open the browser and play some music."
    print("[selftest] loading text-to-speech...")
    speaker = Speaker(cfg)
    start = time.monotonic()
    samples, rate = speaker.synthesize(phrase)
    tts_time = time.monotonic() - start
    samples = np.asarray(samples, dtype=np.float32)
    seconds = len(samples) / rate
    print(f"[selftest] synthesized {seconds:.1f}s of speech in {tts_time:.2f}s")
    resampled = np.interp(np.arange(0, len(samples), rate / 16000), np.arange(len(samples)), samples).astype(np.float32)

    print("[selftest] loading speech-to-text...")
    stt = Transcriber(cfg)
    start = time.monotonic()
    heard = stt.transcribe(resampled)
    print(f"[selftest] transcribed on {stt.device} in {time.monotonic() - start:.2f}s: {heard!r}")

    def norm(s: str) -> str:
        return "".join(c for c in s.lower() if c.isalnum() or c == " ").strip()

    ok = norm(heard) == norm(phrase)
    print("[selftest] PASS" if ok else f"[selftest] FAIL: expected {phrase!r}")
    return 0 if ok else 1


def main() -> None:
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    try:  # make screenshots and mouse coordinates use real pixels on scaled displays
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    config_module.load_env()
    config_module.write_default()
    App().run()
