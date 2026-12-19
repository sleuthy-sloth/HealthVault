"""Local vault text search for the Hub search view.

Scans the Markdown vault (symptoms, medications, providers and research) on
each request — no external service, no network, no AI calls. Multi-term
queries use AND semantics (every term must appear somewhere in the note).
Results carry a plain-text snippet and character highlight spans so the UI
can mark matches without trusting HTML.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..config import Settings
from .vault import MEDS_DIR, PROVIDERS_DIR, RESEARCH_DIR, SYMPTOMS_DIR, iter_notes

MAX_QUERY_CHARS = 200
MAX_TERMS = 12
MAX_RESULTS = 50
SNIPPET_RADIUS = 60
_PUNCTUATION = "\"'“”‘’()[]{}.,;:!?"

_TYPE_FOLDERS: tuple[tuple[str, str], ...] = (
    (SYMPTOMS_DIR, "symptom"),
    (MEDS_DIR, "medication"),
    (PROVIDERS_DIR, "provider"),
    (RESEARCH_DIR, "research"),
)
_TYPES = tuple(type_ for _folder, type_ in _TYPE_FOLDERS)


def _flatten(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return re.sub(r"\s+", " ", value).strip()


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def parse_query(query: str) -> list[str]:
    """Lower-cased unique search terms; raises ValueError on an empty query."""
    q = (query or "").strip()
    if not q:
        raise ValueError("Search query is empty.")
    if len(q) > MAX_QUERY_CHARS:
        q = q[:MAX_QUERY_CHARS]
    terms: list[str] = []
    for raw in q.lower().split():
        term = raw.strip(_PUNCTUATION)
        if term and term not in terms:
            terms.append(term)
        if len(terms) >= MAX_TERMS:
            break
    if not terms:
        raise ValueError("Search query has no usable terms.")
    return terms


def _note_fields(meta: dict, body: str, type_: str) -> list[tuple[str, str, float]]:
    """Return (field_name, normalized_text, weight) for a note's searchable text."""
    fields: list[tuple[str, str, float]] = []

    def add(name: str, value: Any, weight: float) -> None:
        text = _flatten(value)
        if text:
            fields.append((name, text, weight))

    if type_ == "symptom":
        add("description", meta.get("raw_description"), 3.0)
        terms = meta.get("clinical_terms")
        if isinstance(terms, list):
            parts: list[str] = []
            for item in terms:
                if isinstance(item, dict):
                    parts.extend(str(item.get(k) or "") for k in ("term", "code_hint"))
                elif item:
                    parts.append(str(item))
            add("clinical terms", " ".join(parts), 3.0)
        systems = meta.get("body_systems")
        if isinstance(systems, list):
            add("body systems", " ".join(str(x) for x in systems), 2.0)
    elif type_ == "medication":
        add("name", meta.get("name"), 4.0)
        add("dosage", meta.get("dosage"), 1.5)
        add("frequency", meta.get("frequency"), 1.0)
        add("status", meta.get("status"), 1.0)
        changelog = meta.get("changelog")
        if isinstance(changelog, list):
            parts = []
            for entry in changelog:
                if isinstance(entry, dict):
                    parts.append(str(entry.get("change") or ""))
                    parts.append(str(entry.get("reason") or ""))
            add("changelog", " ".join(parts), 2.0)
    elif type_ == "provider":
        add("name", meta.get("name"), 4.0)
        add("specialty", meta.get("specialty"), 2.0)
        focus = meta.get("focus_areas")
        if isinstance(focus, list):
            add("focus areas", " ".join(str(x) for x in focus), 1.5)
    elif type_ == "research":
        add("title", meta.get("title"), 4.0)
        add("summary", meta.get("summary"), 2.5)
        add("excerpt", meta.get("excerpt"), 2.0)
        add("url", meta.get("url"), 1.0)

    add("body", body, 1.0)
    return fields


def _title(meta: dict, type_: str, path: Path) -> str:
    if type_ == "symptom":
        raw = _flatten(meta.get("raw_description"))
        if raw:
            return _truncate(raw, 100)
        terms = meta.get("clinical_terms")
        if isinstance(terms, list):
            for item in terms:
                if isinstance(item, dict) and item.get("term"):
                    return _truncate(_flatten(item["term"]), 100)
                if isinstance(item, str) and item.strip():
                    return _truncate(_flatten(item), 100)
        return path.stem.replace("-", " ")
    if type_ == "medication":
        name = _flatten(meta.get("name")) or path.stem
        dosage = _flatten(meta.get("dosage"))
        return _truncate(f"{name} {dosage}".strip(), 100)
    if type_ == "provider":
        return _truncate(_flatten(meta.get("name")) or path.stem, 100)
    if type_ == "research":
        return _truncate(_flatten(meta.get("title")) or path.stem.replace("-", " "), 100)
    return _truncate(path.stem, 100)


def _find_highlights(snippet: str, terms: list[str]) -> list[dict[str, int]]:
    low = snippet.lower()
    ranges: list[tuple[int, int]] = []
    for term in terms:
        if not term:
            continue
        start = 0
        while True:
            idx = low.find(term, start)
            if idx == -1:
                break
            ranges.append((idx, idx + len(term)))
            start = idx + len(term)
    if not ranges:
        return []
    ranges.sort()
    merged: list[list[int]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [{"start": start, "end": end} for start, end in merged]


def _make_snippet(text: str, terms: list[str]) -> tuple[str, list[dict[str, int]]]:
    low = text.lower()
    first = -1
    longest = 1
    for term in terms:
        longest = max(longest, len(term))
        idx = low.find(term)
        if idx != -1 and (first == -1 or idx < first):
            first = idx
    if first == -1:
        first = 0
    start = max(0, first - SNIPPET_RADIUS)
    end = min(len(text), first + longest + SNIPPET_RADIUS + 40)
    if start > 0:
        space = text.find(" ", start, first)
        if space != -1:
            start = space + 1
    if end < len(text):
        space = text.rfind(" ", first, end)
        if space != -1 and space > first:
            end = space
    snippet = text[start:end].strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    final = f"{prefix}{snippet}{suffix}"
    return final, _find_highlights(final, terms)


def search_vault(settings: Settings, query: str) -> dict[str, Any]:
    terms = parse_query(query)
    vault = settings.vault
    results: list[dict[str, Any]] = []
    counts: dict[str, int] = {type_: 0 for type_ in _TYPES}

    for folder, type_ in _TYPE_FOLDERS:
        for path, meta, body in iter_notes(vault, folder):
            fields = _note_fields(meta, body, type_)
            if not fields:
                continue
            haystack = " ".join(text for _name, text, _weight in fields).lower()
            if not all(term in haystack for term in terms):
                continue

            score = 0.0
            best_text: str | None = None
            best_field_score = -1.0
            for _name, text, weight in fields:
                low = text.lower()
                occurrences = sum(low.count(term) for term in terms)
                distinct = sum(1 for term in terms if term in low)
                if occurrences == 0:
                    continue
                score += weight * min(occurrences, 10) + weight * distinct
                field_score = weight * (distinct * 3 + min(occurrences, 10))
                if field_score > best_field_score:
                    best_field_score = field_score
                    best_text = text
            if best_text is None:
                continue

            snippet, highlights = _make_snippet(best_text, terms)
            try:
                rel = str(path.relative_to(vault)).replace("\\", "/")
            except ValueError:
                rel = path.name
            node_id = str(meta.get("id") or f"{type_}:{rel}")
            results.append(
                {
                    "id": node_id,
                    "type": type_,
                    "title": _title(meta, type_, path),
                    "path": rel,
                    "snippet": snippet,
                    "highlights": highlights,
                    "_score": round(score, 4),
                }
            )
            counts[type_] = counts.get(type_, 0) + 1

    results.sort(key=lambda r: (-r["_score"], r["type"], r["title"].lower()))
    total = len(results)
    truncated = total > MAX_RESULTS
    trimmed = results[:MAX_RESULTS]
    for item in trimmed:
        item.pop("_score", None)
    return {
        "query": (query or "").strip(),
        "terms": terms,
        "total": total,
        "truncated": truncated,
        "counts": counts,
        "results": trimmed,
    }
