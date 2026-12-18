"""POST /api/ingest/{text,voice,photo,research}

Upload hardening + data-loss guards:

- Size caps enforced while streaming to disk (default 25 MB audio /
  15 MB image; override with ``HEALTHVAULT_MAX_AUDIO_MB`` /
  ``HEALTHVAULT_MAX_IMAGE_MB``). Oversized uploads get 413.
- Magic-byte content sniffing: the bytes must match the claimed
  extension family, otherwise 415. Extensions alone are not trusted.
- A failed voice transcription (or any ingest failure after the upload
  was accepted) NEVER deletes the upload: it is quarantined under
  ``00_Inbox/_failed/`` with a ``.error.txt`` note (timestamp + error)
  so it can be retried by hand. The error response names the
  quarantined file.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import Settings, get_settings
from ..models.schemas import (
    MAX_NOTE_CHARS,
    ResearchIngestRequest,
    TextIngestRequest,
)
from ..services import vault as v
from ..services.pipeline import (
    ingest_photo,
    ingest_research,
    ingest_text,
    ingest_voice,
)
from ..services.whisper_svc import TranscriptionUnavailable
from .deps import get_llm

log = logging.getLogger("healthvault.ingest")

router = APIRouter(prefix="/ingest", tags=["ingest"])

_AUDIO_SUFFIXES = {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".flac", ".mp4", ".aac"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tiff"}

_DEFAULT_MAX_AUDIO_MB = 25
_DEFAULT_MAX_IMAGE_MB = 15
_CHUNK = 1024 * 1024


def _max_bytes(env_name: str, default_mb: int) -> int:
    try:
        mb = float(os.environ.get(env_name) or default_mb)
    except ValueError:
        mb = float(default_mb)
    return max(1, int(mb * 1024 * 1024))


# --- magic-byte sniffing ----------------------------------------------------
def _is_ftyp(head: bytes, brands: set[bytes]) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in brands


def sniff_ok(suffix: str, head: bytes) -> bool:
    """True if ``head`` (first bytes of the file) matches ``suffix``."""
    if suffix in {".jpg", ".jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if suffix == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix == ".webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if suffix == ".heic":
        return _is_ftyp(
            head,
            {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"mif2", b"msf1", b"heim", b"heis"},
        )
    if suffix == ".bmp":
        return head.startswith(b"BM")
    if suffix == ".tiff":
        return head.startswith(b"II*\x00") or head.startswith(b"MM\x00*")
    if suffix == ".wav":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if suffix == ".mp3":
        return head.startswith(b"ID3") or (
            len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0
        )
    if suffix == ".ogg":
        return head.startswith(b"OggS")
    if suffix == ".webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if suffix == ".flac":
        return head.startswith(b"fLaC")
    if suffix in {".m4a", ".mp4"}:
        return _is_ftyp(
            head,
            {
                b"M4A ", b"M4B ", b"mp42", b"mp41", b"isom", b"iso2",
                b"avc1", b"dash", b"mp4v", b"F4V ",
            },
        )
    if suffix == ".aac":
        # ADTS frame sync, or an MP4-family container some recorders emit.
        return (
            len(head) >= 2 and head[0] == 0xFF and head[1] & 0xF6 in (0xF0, 0xF8)
        ) or _is_ftyp(head, {b"M4A ", b"mp42", b"isom"})
    return False


def _upload_dir(settings: Settings) -> Path:
    d = settings.vault / v.INBOX_DIR / "_uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_upload(
    settings: Settings, file: UploadFile, allowed: set[str], max_bytes: int
) -> Path:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix or 'unknown'}")
    dest = _upload_dir(settings) / f"{v.new_id('upload')}{suffix}"
    total = 0
    head = b""
    try:
        with dest.open("wb") as out:
            while True:
                chunk = file.file.read(_CHUNK)
                if not chunk:
                    break
                if len(head) < 16:
                    head = (head + chunk)[:16]
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Upload too large: exceeds {max_bytes // (1024 * 1024)} MB limit"
                        ),
                    )
                out.write(chunk)
        if total == 0 or not sniff_ok(suffix, head):
            raise HTTPException(
                status_code=415,
                detail=f"File content does not match its {suffix} extension",
            )
    except BaseException:
        # Rejected/partial uploads are not kept; accepted uploads that
        # later fail ingest are quarantined instead (see _quarantine).
        dest.unlink(missing_ok=True)
        raise
    return dest


def _quarantine(
    settings: Settings, dest: Path, original_name: str, error: BaseException, note: str = ""
) -> str:
    """Move a failed upload to 00_Inbox/_failed/ with an .error.txt note.

    Returns the vault-relative quarantined path. Never deletes the upload;
    if the move itself fails the file stays where it is and that path is
    returned instead.
    """
    failed_dir = settings.vault / v.INBOX_DIR / "_failed"
    failed_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(original_name or dest.name).stem) or "upload"
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    target = v.unique_path(failed_dir / f"{stem}-{stamp}{dest.suffix}")
    try:
        shutil.move(str(dest), str(target))
    except OSError:
        log.exception("Could not quarantine failed upload %s", dest)
        target = dest
    error_note = target.with_name(target.name + ".error.txt")
    lines = [
        f"timestamp: {dt.datetime.now().replace(microsecond=0).isoformat()}",
        f"original_filename: {original_name or '(unknown)'}",
        f"quarantined_as: {target.name}",
        f"error_type: {type(error).__name__}",
        f"error: {error}",
    ]
    if note.strip():
        lines.append(f"patient_note: {note.strip()}")
    lines.append(
        "This upload was NOT deleted. Fix the cause (e.g. start Whisper) "
        "and drop the file into 00_Inbox/ to retry."
    )
    try:
        v.atomic_write_text(error_note, "\n".join(lines) + "\n")
    except OSError:
        log.exception("Could not write quarantine note %s", error_note)
    try:
        return str(target.relative_to(settings.vault)).replace("\\", "/")
    except ValueError:
        return target.name


@router.post("/text")
def ingest_text_route(payload: TextIngestRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return ingest_text(settings, payload.text, llm=get_llm(settings))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/voice")
def ingest_voice_route(
    file: UploadFile = File(...),
    note: str = Form(default="", max_length=MAX_NOTE_CHARS),
    settings: Settings = Depends(get_settings),
) -> dict:
    dest = _save_upload(
        settings,
        file,
        _AUDIO_SUFFIXES,
        _max_bytes("HEALTHVAULT_MAX_AUDIO_MB", _DEFAULT_MAX_AUDIO_MB),
    )
    try:
        result = ingest_voice(settings, dest, note=note, llm=get_llm(settings))
    except TranscriptionUnavailable as exc:
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        raise HTTPException(
            status_code=503,
            detail=(
                f"Transcription unavailable: {exc}. Your recording was not "
                f"deleted; it was quarantined as {quarantined} and can be "
                "retried once transcription is working."
            ),
        ) from exc
    except ValueError as exc:
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        raise HTTPException(
            status_code=400, detail=f"{exc} (upload quarantined as {quarantined})"
        ) from exc
    except FileNotFoundError as exc:
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        raise HTTPException(
            status_code=404, detail=f"{exc} (upload quarantined as {quarantined})"
        ) from exc
    except Exception as exc:  # never lose an accepted recording
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        log.exception("Voice ingest failed; quarantined as %s", quarantined)
        raise HTTPException(
            status_code=500,
            detail=f"Voice ingest failed; upload quarantined as {quarantined}",
        ) from exc
    # Success: pipeline copied the audio into 03_Media, temp can go.
    dest.unlink(missing_ok=True)
    return result


@router.post("/photo")
def ingest_photo_route(
    file: UploadFile = File(...),
    note: str = Form(default="", max_length=MAX_NOTE_CHARS),
    settings: Settings = Depends(get_settings),
) -> dict:
    dest = _save_upload(
        settings,
        file,
        _IMAGE_SUFFIXES,
        _max_bytes("HEALTHVAULT_MAX_IMAGE_MB", _DEFAULT_MAX_IMAGE_MB),
    )
    try:
        result = ingest_photo(settings, dest, note=note, llm=get_llm(settings))
    except ValueError as exc:
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        raise HTTPException(
            status_code=400, detail=f"{exc} (upload quarantined as {quarantined})"
        ) from exc
    except FileNotFoundError as exc:
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        raise HTTPException(
            status_code=404, detail=f"{exc} (upload quarantined as {quarantined})"
        ) from exc
    except Exception as exc:  # never lose an accepted photo
        quarantined = _quarantine(settings, dest, file.filename or "", exc, note)
        log.exception("Photo ingest failed; quarantined as %s", quarantined)
        raise HTTPException(
            status_code=500,
            detail=f"Photo ingest failed; upload quarantined as {quarantined}",
        ) from exc
    dest.unlink(missing_ok=True)
    return result


@router.post("/research")
def ingest_research_route(payload: ResearchIngestRequest, settings: Settings = Depends(get_settings)) -> dict:
    sources = [s.model_dump() for s in payload.sources]
    try:
        return ingest_research(
            settings,
            payload.urls,
            sources=sources,
            source=payload.source,
            llm=get_llm(settings),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
