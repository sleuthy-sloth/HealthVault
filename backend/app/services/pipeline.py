"""Ingest pipeline: text/voice/photo/research -> structured Obsidian notes."""
from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from typing import Any

from ..config import Settings
from . import terminology, vault as v
from .llm import OllamaClient, LLMUnavailable
from .vector_store import VectorStore
from .whisper_svc import transcribe

AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".webm", ".ogg", ".flac", ".mp4", ".aac"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tiff"}
TEXT_EXTS = {".md", ".txt"}


def _rel(vault: Path, path: Path) -> str:
    return str(Path(path).relative_to(Path(vault))).replace("\\", "/")


def _client_or_none(settings: Settings, llm: Any | None) -> Any | None:
    if llm is not None:
        return llm
    try:
        return OllamaClient(settings)
    except Exception:
        return None


def _available(client: Any | None) -> bool:
    try:
        return client is not None and client.available()
    except Exception:
        return False


def _terms_text(terms: Any) -> str:
    if not isinstance(terms, list):
        return ""
    return " ".join(str(t.get("term") or "") for t in terms if isinstance(t, dict) and t.get("term"))


def _index_note(settings: Settings, note_id: str, text: str, client: Any | None, meta: dict | None = None) -> None:
    """Best-effort vector indexing; never breaks ingest."""
    if not text.strip() or not _available(client):
        return
    try:
        store = VectorStore(settings.lancedb)
        vector = client.embed_one(text[:1200])
        store.add([{"id": note_id, "text": text[:1200], "vector": vector, "meta": meta or {}}])
    except Exception:
        pass


def _extract(settings: Settings, raw: str, client: Any | None) -> dict:
    # Merge any extra allowlist rows from the vault's clinical_terms.md.
    extra = terminology.load_term_allowlist(settings.vault / v.SYSTEM_DIR / "clinical_terms.md")
    return terminology.extract_clinical_terms(
        raw, llm=client if _available(client) else None, extra_terms=extra
    )


def _copy_to_media(settings: Settings, source: Path, prefix: str = "") -> tuple[Path, str]:
    month_dir = v.media_month_dir(settings.vault)
    base = f"{prefix}{v.now().strftime('%Y-%m-%d-%H%M')}-{v.slugify(source.stem, 40)}{source.suffix.lower()}"
    dest = v.unique_path(month_dir / base)
    shutil.copy2(source, dest)
    return dest, _rel(settings.vault, dest)


def ingest_text(settings: Settings, text: str, *, llm: Any | None = None) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("text is required")
    client = _client_or_none(settings, llm)
    clinical = _extract(settings, raw, client)
    path, meta = v.write_symptom(settings.vault, raw, clinical, source="text")
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    return {
        "kind": "text",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def ingest_voice(
    settings: Settings,
    audio_path: Path | str,
    *,
    note: str = "",
    llm: Any | None = None,
) -> dict[str, Any]:
    source = Path(audio_path)
    if not source.exists():
        raise FileNotFoundError(f"Audio file not found: {source}")
    transcript = transcribe(source, settings)
    raw = transcript + (f"\n\nPatient note: {note.strip()}" if (note or "").strip() else "")
    client = _client_or_none(settings, llm)
    clinical = _extract(settings, raw, client)

    media_path, media_rel = _copy_to_media(settings, source, prefix="voice-")
    body = (
        f"## Transcript\n\n{transcript}\n\n"
        + (f"## Patient note\n\n{note.strip()}\n\n" if (note or "").strip() else "")
        + f"## Audio\n\n[[{media_rel}]]\n\n"
        + f"> {terminology.DISCLAIMER}\n"
    )
    path, meta = v.write_symptom(
        settings.vault,
        raw,
        clinical,
        related_media=[v.wikilink(media_rel)],
        source="voice",
        body=body,
    )
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    return {
        "kind": "voice",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "media": media_rel,
        "trigger_media_file": media_path.name,
        "transcript": transcript,
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def ingest_photo(
    settings: Settings,
    image_path: Path | str,
    *,
    note: str = "",
    llm: Any | None = None,
) -> dict[str, Any]:
    source = Path(image_path)
    if not source.exists():
        raise FileNotFoundError(f"Photo not found: {source}")
    client = _client_or_none(settings, llm)

    media_path, media_rel = _copy_to_media(settings, source, prefix="photo-")
    description = ""
    if _available(client):
        try:
            from .llm import load_prompt

            prompt = load_prompt("vision_describe").format(filename=media_path.name)
            if (note or "").strip():
                prompt += f"\n\nPatient note context: {note.strip()}"
            description = client.describe_image(media_path, prompt=prompt).strip()
        except (LLMUnavailable, Exception):
            description = ""
    if not description:
        description = (note or "").strip() or f"Photo saved: {source.name}"

    raw = description + (f"\n\nPatient note: {note.strip()}" if (note or "").strip() else "")
    clinical = _extract(settings, raw, client)

    body = (
        f"![[{media_rel}]]\n\n"
        f"## Visual description\n\n{description}\n\n"
        + (f"## Patient note\n\n{note.strip()}\n\n" if (note or "").strip() else "")
        + f"> {terminology.DISCLAIMER}\n"
    )
    path, meta = v.write_symptom(
        settings.vault,
        raw,
        clinical,
        related_media=[v.wikilink(media_rel)],
        source="photo",
        body=body,
    )
    _index_note(
        settings,
        meta["id"],
        f"{raw} {_terms_text(meta.get('clinical_terms'))}",
        client,
        {"type": "symptom"},
    )
    return {
        "kind": "photo",
        "id": meta["id"],
        "note": path.name,
        "path": _rel(settings.vault, path),
        "media": media_rel,
        "trigger_media_file": media_path.name,
        "description": description,
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms"),
        "summary": clinical.get("summary"),
        "clinical_source": clinical.get("source"),
        "dropped_terms": clinical.get("dropped_terms") or [],
        "disclaimer": terminology.DISCLAIMER,
    }


def ingest_research(
    settings: Settings,
    urls: list[str] | None = None,
    *,
    sources: list[dict[str, Any]] | None = None,
    source: str = "manual",
    llm: Any | None = None,
) -> dict[str, Any]:
    """Save research URLs/titles. Does not fetch the web (zero outbound calls)."""
    client = _client_or_none(settings, llm)
    entries: list[dict[str, Any]] = []
    if sources:
        entries.extend(sources)
    for url in urls or []:
        entries.append({"url": url})

    created: list[dict[str, Any]] = []
    skipped: list[str] = []
    for entry in entries:
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        title = entry.get("title") or url
        path, meta, was_created = v.write_research_note(
            settings.vault, url, title=str(title), source=source
        )
        if not was_created:
            skipped.append(url)
            continue
        _index_note(
            settings,
            meta["id"],
            f"{meta.get('title')} {url}",
            client,
            {"type": "research"},
        )
        created.append(
            {
                "id": meta["id"],
                "url": url,
                "title": meta.get("title"),
                "path": _rel(settings.vault, path),
            }
        )
    return {"kind": "research", "created": created, "skipped": skipped}


def process_inbox_file(
    settings: Settings, file_path: Path | str, *, llm: Any | None = None
) -> dict[str, Any]:
    """Process one 00_Inbox file, then archive the original under 00_Inbox/_processed/."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Inbox file not found: {path}")
    suffix = path.suffix.lower()

    if suffix in IMAGE_EXTS:
        result = ingest_photo(settings, path, llm=llm)
    elif suffix in AUDIO_EXTS:
        result = ingest_voice(settings, path, llm=llm)
    elif suffix in TEXT_EXTS:
        text = path.read_text(encoding="utf-8", errors="replace")
        result = ingest_text(settings, text, llm=llm)
    else:
        raise ValueError(f"Unsupported inbox file type: {path.suffix}")

    processed = settings.vault / v.INBOX_DIR / "_processed"
    processed.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(path), str(v.unique_path(processed / path.name)))
    except Exception:
        pass
    return result
