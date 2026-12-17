"""Read-only ICS parsing to keep provider last_visit / next_visit in sync."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

from ..config import Settings
from .vault import PROVIDERS_DIR, iter_notes, now, update_note


def unfold_ics(text: str) -> list[str]:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw.rstrip("\r"))
    return lines


def _parse_value_dt(value: str, params: dict[str, str]) -> dt.datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        try:
            d = dt.date(int(value[:4]), int(value[4:6]), int(value[6:8]))
            return dt.datetime(d.year, d.month, d.day)
        except ValueError:
            return None
    m = re.match(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z)?$", value)
    if not m:
        return None
    y, mo, d, h, mi, s, z = m.groups()
    try:
        out = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
    except ValueError:
        return None
    if z:  # UTC -> local naive
        out = out.replace(tzinfo=dt.timezone.utc).astimezone().replace(tzinfo=None)
    return out


def parse_ics(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in unfold_ics(text):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current is not None and current.get("start") is not None:
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_part, value = line.split(":", 1)
        parts = name_part.split(";")
        key = parts[0].upper()
        params = {}
        for p in parts[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                params[k.upper()] = v.upper()
        if key == "SUMMARY":
            current["summary"] = value.replace("\\,", ",").replace("\\n", " ").strip()
        elif key == "DTSTART":
            current["start"] = _parse_value_dt(value, params)
        elif key == "DTEND":
            current["end"] = _parse_value_dt(value, params)
        elif key == "UID":
            current["uid"] = value.strip()
    return events


def _normalize_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    n = re.sub(r"\b(dr|md|do|np|pa)\b\.?", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _summary_matches_provider(summary: str, provider_name: str) -> bool:
    s = _normalize_name(summary)
    p = _normalize_name(provider_name)
    if not s or not p:
        return False
    if p in s:
        return True
    tokens = [t for t in p.split() if len(t) >= 3]
    if not tokens:
        return False
    # Full name match first; otherwise require the last name and another token
    last = tokens[-1]
    return last in s.split()


def apply_calendar(settings: Settings, ics_text: str | None = None) -> dict[str, Any]:
    """Parse ICS (given text or settings.calendar_file) and update provider dates."""
    if ics_text is None:
        cal = settings.calendar_file
        if cal is None or not Path(cal).exists():
            return {"events": 0, "providers_updated": 0, "updated": [], "error": "No calendar ICS configured"}
        ics_text = Path(cal).read_text(encoding="utf-8", errors="replace")

    events = parse_ics(ics_text)
    today = now()
    updated: list[dict[str, Any]] = []

    for path, meta, _body in iter_notes(settings.vault, PROVIDERS_DIR):
        name = str(meta.get("name") or "")
        if not name:
            continue
        matched = [e for e in events if _summary_matches_provider(str(e.get("summary") or ""), name)]
        if not matched:
            continue
        past = [e["start"] for e in matched if e["start"] < today]
        future = sorted(e["start"] for e in matched if e["start"] >= today)

        updates: dict[str, Any] = {}
        if past:
            latest = max(past).date()
            updates["last_visit"] = latest
        if future:
            updates["next_visit"] = future[0].date()
        if updates:
            update_note(path, updates)
            updated.append({"path": str(path), **{k: v.isoformat() for k, v in updates.items()}})

    return {"events": len(events), "providers_updated": len(updated), "updated": updated}
