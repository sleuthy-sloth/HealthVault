"""Local audio transcription via faster-whisper (lazy import)."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from ..config import Settings

__all__ = ["TranscriptionUnavailable", "transcribe"]


class TranscriptionUnavailable(RuntimeError):
    """faster-whisper is not installed or transcription failed."""


_models: dict[str, Any] = {}
_lock = threading.Lock()


def _get_model(model_name: str):
    try:
        from faster_whisper import WhisperModel  # lazy import
    except ImportError as exc:
        raise TranscriptionUnavailable(
            "faster-whisper is not installed. Install backend/requirements-ai.txt on the Hub."
        ) from exc

    with _lock:
        model = _models.get(model_name)
        if model is None:
            try:
                model = WhisperModel(model_name, device="auto", compute_type="default")
            except Exception:
                model = WhisperModel(model_name, device="cpu", compute_type="int8")
            _models[model_name] = model
    return model


def transcribe(audio_path: Path | str, settings: Settings, *, model_name: str | None = None) -> str:
    path = Path(audio_path)
    if not path.exists():
        raise TranscriptionUnavailable(f"Audio file not found: {path}")
    model = _get_model(model_name or settings.whisper_model)
    try:
        segments, _info = model.transcribe(str(path), vad_filter=True)
        text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip())
    except Exception as exc:
        raise TranscriptionUnavailable(f"Transcription failed: {exc}") from exc
    text = text.strip()
    if not text:
        raise TranscriptionUnavailable("Transcription returned no speech")
    return text
