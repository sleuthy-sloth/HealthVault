"""Obsidian vault I/O: Markdown + YAML frontmatter, slugs, ids, note helpers.

All note writes are atomic (temp file in the same directory + ``os.replace``)
so a crash mid-write can never leave a truncated note behind. This covers
every writer that goes through :func:`write_note`/:func:`update_note`,
including calendar sync (which updates providers via ``update_note``).

Delete propagation: the vault is the source of truth. Deleting a note file
and then rebuilding the graph (``POST /api/graph/rebuild``) removes its
graph node/edges and prunes/replaces its vectors in the derived stores.
See ``docs/BACKUP.md`` for the full delete + backup-purge procedure.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Iterator

import frontmatter

from ..config import Settings

SYMPTOMS_DIR = "01_Symptoms"
MEDS_DIR = "02_Medications"
MEDIA_DIR = "03_Media"
RESEARCH_DIR = "04_Research"
PROVIDERS_DIR = "05_Providers"
REPORTS_DIR = "06_Reports"
INBOX_DIR = "00_Inbox"
SYSTEM_DIR = "_system"

VAULT_SUBDIRS = [
    INBOX_DIR,
    SYMPTOMS_DIR,
    MEDS_DIR,
    MEDIA_DIR,
    RESEARCH_DIR,
    PROVIDERS_DIR,
    REPORTS_DIR,
    SYSTEM_DIR,
    f"{INBOX_DIR}/_processed",
    f"{INBOX_DIR}/_failed",
]

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, max_len: int = 48) -> str:
    slug = _SLUG_RE.sub("-", (text or "").lower()).strip("-")
    if not slug:
        slug = "note"
    return slug[:max_len].rstrip("-") or "note"


def now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


def iso(value: Any) -> str:
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return str(value)


def parse_datetime(value: Any) -> dt.datetime | None:
    """Parse YAML date/datetime values and ISO strings to naive local datetimes."""
    if isinstance(value, dt.datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    if isinstance(value, str) and value.strip():
        s = value.strip().replace("Z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(s)
        except ValueError:
            try:
                parsed = dt.datetime.combine(dt.date.fromisoformat(s[:10]), dt.time())
            except ValueError:
                return None
        if parsed.tzinfo:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    return None


def new_id(prefix: str) -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:4]}"


def ensure_vault(vault: Path) -> Path:
    for sub in VAULT_SUBDIRS:
        (vault / sub).mkdir(parents=True, exist_ok=True)
    return vault


def media_month_dir(vault: Path, when: dt.datetime | None = None) -> Path:
    when = when or now()
    d = vault / MEDIA_DIR / when.strftime("%Y-%m")
    d.mkdir(parents=True, exist_ok=True)
    return d


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not candidate.exists():
            return candidate
        i += 1


def read_note(path: Path) -> tuple[dict, str]:
    post = frontmatter.load(str(path))
    return dict(post.metadata), post.content


def sanitize_title(text: Any, max_len: int = 300) -> str:
    """Strip Markdown/HTML injection from a title written into a vault note.

    Titles can come from untrusted places (saved web pages, LLM output), so
    links, images, wikilinks, headings, blockquotes, raw HTML and emphasis
    markers are removed and the result is collapsed to a single line. Link
    text is kept; link/image targets are dropped.
    """
    out = str(text or "")
    out = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", out)  # images (incl. target)
    out = re.sub(r"!\[\[[^\]]*\]\]", "", out)  # Obsidian embeds
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)  # links -> link text
    out = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", out)  # [[target|label]]
    out = re.sub(r"\[\[([^\]]+)\]\]", r"\1", out)  # [[target]]
    out = re.sub(r"<[^>]+>", "", out)  # raw HTML
    out = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", out)  # headings
    out = re.sub(r"(?m)^\s*>\s?", "", out)  # blockquotes
    out = out.replace("**", "").replace("__", "").replace("`", "")
    out = re.sub(r"\s+", " ", out).strip(" #>-")
    return out[:max_len].rstrip()


def atomic_write_text(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` atomically (same-dir temp + os.replace).

    A crash leaves either the old file or the new file, never a truncated
    mix, and the temp file is cleaned up on failure.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def write_note(path: Path, metadata: dict[str, Any], body: str) -> Path:
    clean = {k: v for k, v in metadata.items() if v is not None}
    if isinstance(clean.get("title"), str):
        clean["title"] = sanitize_title(clean["title"])
    post = frontmatter.Post(body, **clean)
    return atomic_write_text(path, frontmatter.dumps(post, sort_keys=False) + "\n")


def update_note(path: Path, updates: dict[str, Any], body: str | None = None) -> dict:
    meta, existing_body = read_note(path)
    meta.update(updates)
    write_note(path, meta, existing_body if body is None else body)
    return meta


def iter_notes(vault: Path, subdir: str) -> Iterator[tuple[Path, dict, str]]:
    root = vault / subdir
    if not root.exists():
        return
    for path in sorted(root.rglob("*.md")):
        if path.name.startswith("_"):
            continue
        try:
            meta, body = read_note(path)
        except Exception:
            continue
        yield path, meta, body


NOTE_DIRS = [SYMPTOMS_DIR, MEDS_DIR, RESEARCH_DIR, PROVIDERS_DIR, REPORTS_DIR]


def find_note_by_id(vault: Path, note_id: str) -> tuple[Path, dict, str] | None:
    """Locate a note by frontmatter ``id`` across the content folders."""
    wanted = str(note_id or "").strip()
    if not wanted:
        return None
    for sub in NOTE_DIRS:
        for path, meta, body in iter_notes(vault, sub):
            if str(meta.get("id") or "") == wanted:
                return path, meta, body
    return None


def wikilink(path_or_name: str) -> str:
    return f"[[{path_or_name}]]"


def write_symptom(
    vault: Path,
    raw_text: str,
    clinical: dict,
    *,
    severity: int | None = None,
    related_meds: list[str] | None = None,
    related_media: list[str] | None = None,
    related_research: list[str] | None = None,
    when: dt.datetime | None = None,
    body: str = "",
    source: str | None = None,
) -> tuple[Path, dict]:
    ensure_vault(vault)
    when = when or now()
    summary = clinical.get("summary") or raw_text
    slug = slugify(summary)[:40]
    filename = f"{when.strftime('%Y-%m-%d-%H%M')}-{slug}.md"
    path = unique_path(vault / SYMPTOMS_DIR / filename)

    # Severity is patient-entered only (parsed from their words upstream);
    # clamp any manually supplied value to the 1-10 scale.
    raw_severity = severity if severity is not None else clinical.get("severity")
    if isinstance(raw_severity, bool) or not isinstance(raw_severity, (int, float)):
        clamped_severity = None
    else:
        clamped_severity = max(1, min(10, int(round(raw_severity))))

    meta: dict[str, Any] = {
        "id": new_id("sym"),
        "type": "symptom",
        "date": when,
        "severity": clamped_severity,
        "body_systems": clinical.get("body_systems") or [],
        "raw_description": raw_text,
        "clinical_terms": clinical.get("clinical_terms") or [],
        "related_meds": related_meds or [],
        "related_media": related_media or [],
        "related_research": related_research or [],
        "status": "processed",
    }
    if source:
        meta["source"] = source
    dropped = clinical.get("dropped_terms") or []
    if dropped:
        # LLM terms that were not on the allowlist (possibly diagnostic):
        # dropped from clinical_terms, flagged here for review.
        meta["unverified_terms_dropped"] = list(dropped)
    body_md = body.strip() or (
        f"## Raw description\n\n{raw_text}\n\n"
        "> Patient-reported symptom summary & clinical terminology reference — not a diagnosis.\n"
    )
    write_note(path, meta, body_md)
    return path, meta


def write_research_note(
    vault: Path,
    url: str,
    *,
    title: str | None = None,
    source: str = "manual",
    summary: str | None = None,
) -> tuple[Path, dict, bool]:
    ensure_vault(vault)
    # URLs land inside <...> in the note body; drop whitespace/angle
    # brackets so a crafted URL cannot break out into Markdown/HTML.
    url = re.sub(r"[\s<>]+", "", url or "")
    if not url:
        raise ValueError("url is required")
    # Skip duplicates by frontmatter url.
    for existing_path, meta, _ in iter_notes(vault, RESEARCH_DIR):
        if str(meta.get("url", "")).strip() == url:
            return existing_path, meta, False

    title = sanitize_title(title or url) or url
    slug = slugify(title)[:60]
    path = unique_path(vault / RESEARCH_DIR / f"{slug}.md")
    meta = {
        "id": new_id("res"),
        "type": "research",
        "url": url,
        "title": title,
        "date": now(),
        "source": source,
        "status": "captured",
        "summary": summary or "",
    }
    body = (
        f"# {title}\n\n"
        f"<{url}>\n\n"
        "## Why this was saved\n\n"
        "_(Auto-captured. Relevance explanations are generated on the mind map when this "
        "note is linked to a symptom.)_\n"
    )
    write_note(path, meta, body)
    return path, meta, True
