"""Microphone capture: push-to-talk recording and hands-free utterance detection."""
from __future__ import annotations

import collections
import threading
from typing import Callable

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
FRAME = 480  # 30 ms


class Recorder:
    """Push-to-talk: start(), then stop() returns the audio as float32 mono 16 kHz."""

    def __init__(self, device: int | None = None):
        self.device = device
        self._chunks: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                return
            self._chunks = []
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=FRAME, device=self.device, callback=self._on_audio,
            )
            self._stream.start()

    def _on_audio(self, indata, frames, time, status) -> None:
        self._chunks.append(indata[:, 0].copy())

    def stop(self) -> np.ndarray:
        with self._lock:
            if self._stream is None:
                return np.zeros(0, dtype=np.float32)
            self._stream.stop()
            self._stream.close()
            self._stream = None
            chunks, self._chunks = self._chunks, []
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    @property
    def active(self) -> bool:
        return self._stream is not None


class HandsFree:
    """Open-mic mode. Calls on_utterance(audio) each time the speaker pauses.

    Uses an adaptive energy threshold: the noise floor tracks quiet frames, and
    speech is anything well above it. Set `muted` while the assistant is talking
    so it does not hear itself through the speakers.
    """

    def __init__(self, on_utterance: Callable[[np.ndarray], None],
                 on_speech_start: Callable[[], None] | None = None,
                 silence_ms: int = 800, device: int | None = None):
        self.on_utterance = on_utterance
        self.on_speech_start = on_speech_start
        self.device = device
        self.muted = False
        self._silence_frames = max(1, silence_ms // 30)
        self._stream: sd.InputStream | None = None
        self._floor = 0.003
        self._preroll: collections.deque[np.ndarray] = collections.deque(maxlen=10)
        self._speech: list[np.ndarray] = []
        self._in_speech = False
        self._loud_run = 0
        self._quiet_run = 0

    @property
    def active(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        if self._stream is not None:
            return
        self._reset()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            blocksize=FRAME, device=self.device, callback=self._on_audio,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream is None:
            return
        self._stream.stop()
        self._stream.close()
        self._stream = None
        self._reset()

    def _reset(self) -> None:
        self._preroll.clear()
        self._speech = []
        self._in_speech = False
        self._loud_run = 0
        self._quiet_run = 0

    def _on_audio(self, indata, frames, time, status) -> None:
        frame = indata[:, 0].copy()
        if self.muted:
            if self._in_speech or self._preroll:
                self._reset()
            return
        rms = float(np.sqrt(np.mean(frame * frame)))
        threshold = max(self._floor * 3.5, 0.01)
        loud = rms > threshold

        if not self._in_speech:
            self._preroll.append(frame)
            if loud:
                self._loud_run += 1
            else:
                self._loud_run = 0
                self._floor = 0.95 * self._floor + 0.05 * rms
            if self._loud_run >= 3:  # 90 ms of sustained sound starts an utterance
                self._in_speech = True
                self._speech = list(self._preroll)
                self._preroll.clear()
                self._quiet_run = 0
                if self.on_speech_start:
                    self.on_speech_start()
            return

        self._speech.append(frame)
        self._quiet_run = 0 if loud else self._quiet_run + 1
        too_long = len(self._speech) * FRAME > SAMPLE_RATE * 60
        if self._quiet_run >= self._silence_frames or too_long:
            audio = np.concatenate(self._speech)
            voiced = len(audio) - self._quiet_run * FRAME
            self._reset()
            if voiced >= SAMPLE_RATE * 0.3:
                # Hand off to another thread: never block the audio callback.
                threading.Thread(target=self.on_utterance, args=(audio,), daemon=True).start()
