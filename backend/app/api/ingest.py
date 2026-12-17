"""POST /api/ingest/{text,voice,photo,research}"""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..config import Settings, get_settings
from ..models.schemas import (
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

router = APIRouter(prefix="/ingest", tags=["ingest"])

_AUDIO_SUFFIXES = {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".flac", ".mp4", ".aac"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tiff"}


def _upload_dir(settings: Settings) -> Path:
    d = settings.vault / v.INBOX_DIR / "_uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_upload(settings: Settings, file: UploadFile, allowed: set[str]) -> Path:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix or 'unknown'}")
    dest = _upload_dir(settings) / f"{v.new_id('upload')}{suffix}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    return dest


@router.post("/text")
def ingest_text_route(payload: TextIngestRequest, settings: Settings = Depends(get_settings)) -> dict:
    try:
        return ingest_text(settings, payload.text, llm=get_llm(settings))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/voice")
def ingest_voice_route(
    file: UploadFile = File(...),
    note: str = Form(default=""),
    settings: Settings = Depends(get_settings),
) -> dict:
    dest = _save_upload(settings, file, _AUDIO_SUFFIXES)
    try:
        return ingest_voice(settings, dest, note=note, llm=get_llm(settings))
    except TranscriptionUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        dest.unlink(missing_ok=True)


@router.post("/photo")
def ingest_photo_route(
    file: UploadFile = File(...),
    note: str = Form(default=""),
    settings: Settings = Depends(get_settings),
) -> dict:
    dest = _save_upload(settings, file, _IMAGE_SUFFIXES)
    try:
        return ingest_photo(settings, dest, note=note, llm=get_llm(settings))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        dest.unlink(missing_ok=True)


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
