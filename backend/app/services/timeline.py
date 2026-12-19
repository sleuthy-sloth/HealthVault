"""Local timeline data for /timeline: symptoms, severity and medication changes.

Scans 01_Symptoms and 02_Medications in the vault for a 3, 6 or 12 month
window ending now. No network, no AI, no writes. Node ids match the graph
nodes so each entry can open in the Mind Map node drawer.
"""
from __future__ import annotations

import calendar as _calendar
import datetime as dt
import re
from typing import Any

from ..config import Settings
from .vault import (
    MEDS_DIR,
    SYMPTOMS_DIR,
    iter_notes,
    now,
    parse_datetime,
)

VALID_MONTHS = (3, 6, 12)
SNIPPET_LIMIT = 240


def _one_line(value: Any, limit: int = SNIPPET_LIMIT) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _months_ago(moment: dt.datetime, months: int) -> dt.datetime:
    month_index = moment.year * 12 + (moment.month - 1) - months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    day = min(moment.day, _calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def _rel(vault, path) -> str:
    return str(path.relative_to(vault)).replace("\\", "/")


def _symptom_title(meta: dict, path) -> str:
    raw = _one_line(meta.get("raw_description"), 120)
    if raw:
        return raw
    terms = meta.get("clinical_terms")
    if isinstance(terms, list):
        for item in terms:
            if isinstance(item, dict) and item.get("term"):
                return _one_line(item["term"], 120)
    return _one_line(path.stem.replace("-", " "), 120)


def _symptom_snippet(meta: dict, body: str) -> str:
    raw = _one_line(meta.get("raw_description"), SNIPPET_LIMIT)
    if raw:
        terms = meta.get("clinical_terms")
        names: list[str] = []
        if isinstance(terms, list):
            for item in terms:
                if isinstance(item, dict) and item.get("term"):
                    names.append(str(item["term"]))
        if names:
            return _one_line(f"{raw} — {', '.join(names)}", SNIPPET_LIMIT)
        return raw
    return _one_line(body, SNIPPET_LIMIT)


def _severity_value(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number < 1 or number > 10:
        return None
    return int(round(number))


def build_timeline(
    settings: Settings,
    months: int = 6,
    *,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    if months not in VALID_MONTHS:
        raise ValueError("months must be 3, 6 or 12.")
    end = now_dt or now()
    start = _months_ago(end, months)
    vault = settings.vault

    def in_range(when: dt.datetime | None) -> bool:
        return when is not None and start <= when <= end

    entries: list[dict[str, Any]] = []
    severity_points: list[dict[str, Any]] = []
    medication_markers: list[dict[str, Any]] = []

    for path, meta, body in iter_notes(vault, SYMPTOMS_DIR):
        when = parse_datetime(meta.get("date"))
        if not in_range(when):
            continue
        rel = _rel(vault, path)
        node_id = str(meta.get("id") or f"symptom:{rel}")
        severity = _severity_value(meta.get("severity"))
        entries.append(
            {
                "id": node_id,
                "type": "symptom",
                "date": when.isoformat(),
                "severity": severity,
                "title": _symptom_title(meta, path),
                "snippet": _symptom_snippet(meta, body),
                "path": rel,
            }
        )
        if severity is not None:
            severity_points.append(
                {
                    "id": node_id,
                    "date": when.isoformat(),
                    "severity": severity,
                }
            )

    for path, meta, _body in iter_notes(vault, MEDS_DIR):
        rel = _rel(vault, path)
        node_id = str(meta.get("id") or f"medication:{rel}")
        name = _one_line(meta.get("name") or path.stem, 80)
        dosage = _one_line(meta.get("dosage"), 40)
        title = f"{name} {dosage}".strip() or name
        seen_dates: set[dt.date] = set()

        changelog = meta.get("changelog")
        if isinstance(changelog, list):
            for item in changelog:
                if not isinstance(item, dict):
                    continue
                when = parse_datetime(item.get("date"))
                if not in_range(when):
                    continue
                change = _one_line(item.get("change") or "Medication change", 160)
                reason = _one_line(item.get("reason"), 160)
                snippet = f"{change}" + (f" — {reason}" if reason else "")
                entries.append(
                    {
                        "id": node_id,
                        "type": "medication",
                        "date": when.isoformat(),
                        "severity": None,
                        "title": title,
                        "snippet": _one_line(snippet, SNIPPET_LIMIT),
                        "path": rel,
                    }
                )
                medication_markers.append(
                    {
                        "id": node_id,
                        "date": when.isoformat(),
                        "label": _one_line(f"{title}: {change}", 160),
                    }
                )
                seen_dates.add(when.date())

        started = parse_datetime(meta.get("started"))
        if in_range(started) and started.date() not in seen_dates:
            snippet = f"Started {title}"
            entries.append(
                {
                    "id": node_id,
                    "type": "medication",
                    "date": started.isoformat(),
                    "severity": None,
                    "title": title,
                    "snippet": snippet,
                    "path": rel,
                }
            )
            medication_markers.append(
                {
                    "id": node_id,
                    "date": started.isoformat(),
                    "label": snippet,
                }
            )

    entries.sort(key=lambda e: (e["date"], 0 if e["type"] == "symptom" else 1, e["title"]))
    severity_points.sort(key=lambda p: p["date"])
    medication_markers.sort(key=lambda m: m["date"])

    return {
        "months": months,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "symptom_count": sum(1 for e in entries if e["type"] == "symptom"),
        "medication_change_count": sum(1 for e in entries if e["type"] == "medication"),
        "severity_points": severity_points,
        "medication_markers": medication_markers,
        "entries": entries,
    }
