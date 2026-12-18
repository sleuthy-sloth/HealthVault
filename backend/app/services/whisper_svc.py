"""Local audio transcription via faster-whisper (lazy import).

Model download disclosure: faster-whisper downloads the model weights from
Hugging Face on first use. No audio/PHI is sent — only the model download
request — but it is a network call, so HealthVault is not fully offline
until the model is cached. To go fully offline: let it download once (or
pre-download the model directory), then set WHISPER_LOCAL_FILES_ONLY=true
in .env (optionally WHISPER_MODEL_PATH=/path/to/model). With
local_files_only set, a missing model fails loudly instead of downloading.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from ..config import Settings

__all__ = ["TranscriptionUnavailable", "transcribe"]

log = logging.getLogger("healthvault.whisper")


class TranscriptionUnavailable(RuntimeError):
    """faster-whisper is not installed or transcription failed."""


_models: dict[str, Any] = {}
_lock = threading.Lock()


def _get_model(settings: Settings, model_name: str | None = None):
    try:
        from faster_whisper import WhisperModel  # lazy import
    except ImportError as exc:
        raise TranscriptionUnavailable(
            "faster-whisper is not installed. Install backend/requirements-ai.txt on the Hub."
        ) from exc

    source = (
        str(Path(settings.whisper_model_path).expanduser())
        if settings.whisper_model_path
        else (model_name or settings.whisper_model)
    )
    local_only = bool(settings.whisper_local_files_only or settings.whisper_model_path)
    cache_key = f"{source}|local_only={local_only}"
    with _lock:
        model = _models.get(cache_key)
        if model is None:
            if not local_only:
                log.warning(
                    "Loading Whisper model %r: faster-whisper may download weights "
                    "from Hugging Face on first use (no audio is sent). Set "
                    "WHISPER_LOCAL_FILES_ONLY=true after the first download for "
                    "fully offline transcription.",
                    source,
                )
            try:
                model = WhisperModel(
                    source,
                    device="auto",
                    compute_type="default",
                    local_files_only=local_only,
                )
            except Exception:
                if local_only:
                    raise TranscriptionUnavailable(
                        f"Whisper model {source!r} not found locally and "
                        "WHISPER_LOCAL_FILES_ONLY is set. Pre-download the model "
                        "or unset it to allow the one-time Hugging Face download."
                    ) from None
                model = WhisperModel(
                    source, device="cpu", compute_type="int8", local_files_only=local_only
                )
            _models[cache_key] = model
    return model


def transcribe(audio_path: Path | str, settings: Settings, *, model_name: str | None = None) -> str:
    path = Path(audio_path)
    if not path.exists():
        raise TranscriptionUnavailable(f"Audio file not found: {path}")
    model = _get_model(settings, model_name)
    try:
        segments, _info = model.transcribe(str(path), vad_filter=True)
        text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip())
    except Exception as exc:
        raise TranscriptionUnavailable(f"Transcription failed: {exc}") from exc
    text = text.strip()
    if not text:
        raise TranscriptionUnavailable("Transcription returned no speech")
    return text
