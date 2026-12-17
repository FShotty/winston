"""Speech to text with faster-whisper. Runs fully on this PC."""
from __future__ import annotations

import re
import sys
import threading

import numpy as np

from .config import MODELS_DIR, Config

# Whisper invents these on silence or noise; drop them.
_HALLUCINATIONS = {"", "you", "thank you.", "thanks for watching!", "thank you for watching.", ".", "bye."}


def tidy(text: str) -> str:
    """On a word said over and over ("no no no"), Whisper can loop and write it hundreds of times."""
    return re.sub(r"\b(\w+)(?:[\s,.!?]+\1\b){3,}", r"\1 \1 \1", text, flags=re.IGNORECASE)


def _expose_nvidia_dlls() -> None:
    """Let the speech model find the CUDA libraries installed by the nvidia-* pip packages."""
    import os
    import sys
    from pathlib import Path

    if not hasattr(os, "add_dll_directory"):  # Windows only
        return
    for site in map(Path, sys.path):
        for bin_dir in (site / "nvidia").glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"


class Transcriber:
    def __init__(self, cfg: Config):
        from faster_whisper import WhisperModel

        self.language = cfg.stt_language or None
        self.hotwords = cfg.wake_word or None  # nudges recognition towards spelling the name right
        self._lock = threading.Lock()          # the hotkey worker and the wake-word listener share the model
        cache = str(MODELS_DIR / "whisper")
        self.model = None
        attempts = []
        if cfg.stt_device == "cuda" or (cfg.stt_device == "auto" and sys.platform != "darwin"):  # no CUDA on a Mac
            _expose_nvidia_dlls()
            attempts.append(("cuda", "float16"))
        if cfg.stt_device in ("auto", "cpu"):
            attempts.append(("cpu", "int8"))
        last_error: Exception | None = None
        for device, compute in attempts:
            try:
                model = WhisperModel(cfg.stt_model, device=device, compute_type=compute, download_root=cache)
                # CUDA can load and still fail at first use when its DLLs are missing: prove it works.
                list(model.transcribe(np.zeros(16000, dtype=np.float32), language=self.language)[0])
                self.model, self.device = model, device
                break
            except Exception as exc:  # fall through to the next device
                last_error = exc
        if self.model is None:
            raise RuntimeError(f"Could not load speech model {cfg.stt_model!r}: {last_error}")

    def transcribe(self, audio: np.ndarray) -> str:
        """audio: float32 mono 16 kHz. Returns the text, or '' if nothing was said."""
        if len(audio) < 16000 * 0.25:
            return ""
        with self._lock:
            segments, _ = self.model.transcribe(
                audio, language=self.language, beam_size=1, vad_filter=True,
                condition_on_previous_text=False, hotwords=self.hotwords,
            )
            text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8).strip()
        text = tidy(text)
        return "" if text.lower() in _HALLUCINATIONS else text
