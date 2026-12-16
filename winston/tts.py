"""Text to speech with Kokoro (local). Speaks sentence by sentence and can be interrupted."""
from __future__ import annotations

import queue
import re
import threading
import time
import urllib.request
from typing import Callable

import numpy as np
import sounddevice as sd

from .config import MODELS_DIR, Config

_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")


def _ensure_models() -> tuple[str, str]:
    target = MODELS_DIR / "kokoro"
    target.mkdir(parents=True, exist_ok=True)
    for name in _FILES:
        path = target / name
        if not path.exists():
            print(f"[tts] downloading {name} (one time)...")
            tmp = path.with_suffix(path.suffix + ".part")
            urllib.request.urlretrieve(_RELEASE + name, tmp)
            tmp.rename(path)
    return str(target / _FILES[0]), str(target / _FILES[1])


def speakable(text: str) -> str:
    """Turn chat/markdown text into something that sounds right read aloud."""
    text = re.sub(r"```.*?```", " (code omitted) ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)      # [label](url) -> label
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"^\s*[#>\-*•]+\s*", "", text, flags=re.M)    # headings, bullets, quotes
    text = re.sub(r"[*_~|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?:;])\s+", text)
    return [p.strip() for p in parts if p.strip()]


class Speaker:
    def __init__(self, cfg: Config):
        from kokoro_onnx import Kokoro

        model, voices = _ensure_models()
        self.kokoro = Kokoro(model, voices)
        self.voice = cfg.tts_voice
        self.speed = cfg.tts_speed
        self.device = cfg.output_device
        self.on_state: Callable[[bool], None] | None = None  # called with True/False as speech starts/ends
        self.on_playback: Callable[[], None] | None = None   # called the moment sound is about to come out
        self._queue: queue.Queue[tuple[int, str]] = queue.Queue()
        self._generation = 0  # bumping this cancels everything queued before
        self._speaking = False
        self._paused = False
        threading.Thread(target=self._run, daemon=True).start()

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        """Fall silent at once but keep everything queued, in case the interruption was a false alarm."""
        self._paused = True

    def resume(self) -> None:
        """Carry on after pause(), repeating the sentence that was cut off."""
        self._paused = False

    @property
    def speaking(self) -> bool:
        return self._speaking or not self._queue.empty()

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        return self.kokoro.create(text, voice=self.voice, speed=self.speed, lang="en-us")

    def say(self, text: str) -> None:
        """Queue text to be spoken. Returns immediately."""
        for sentence in split_sentences(speakable(text)):
            self._queue.put((self._generation, sentence))

    def stop(self) -> None:
        """Cut off speech now and drop anything queued."""
        self._generation += 1
        self._paused = False

    def wait(self) -> None:
        self._queue.join()

    def _run(self) -> None:
        while True:
            generation, sentence = self._queue.get()
            try:
                if generation != self._generation:
                    continue
                if not self._speaking:
                    self._speaking = True
                    if self.on_state:
                        self.on_state(True)
                samples, rate = self.synthesize(sentence)
                while self._paused and generation == self._generation:
                    time.sleep(0.05)
                self._play(np.asarray(samples, dtype=np.float32), rate, generation)
            except Exception as exc:
                print(f"[tts] {exc}")
            finally:
                self._queue.task_done()
                if self._queue.empty() and self._speaking:
                    self._speaking = False
                    if self.on_state:
                        self.on_state(False)

    def _play(self, samples: np.ndarray, rate: int, generation: int) -> None:
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=self.device) as stream:
            start = 0
            if self.on_playback:
                self.on_playback()
            while start < len(samples):  # 100 ms slices so stop() and pause() are quick
                if generation != self._generation:
                    stream.abort()
                    return
                if self._paused:
                    stream.abort()  # drop what is buffered so the silence is immediate
                    while self._paused and generation == self._generation:
                        time.sleep(0.05)
                    if generation != self._generation:
                        return
                    stream.start()
                    if self.on_playback:
                        self.on_playback()
                    start = 0  # say the interrupted sentence again from its beginning
                    continue
                stream.write(samples[start:start + 2400].reshape(-1, 1))
                start += 2400
