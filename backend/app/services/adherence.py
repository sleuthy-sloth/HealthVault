"""Local medication adherence tracking for /adherence.

Reads active medications from 02_Medications/ and each note's ``adherence``
frontmatter — a list of ``{date, status, at}`` check-ins — with no network,
no AI and no extra notes. Check-ins are written back into the medication
note's frontmatter atomically via ``update_note``: marking today's dose
taken/skipped records one entry for that date, marking it again clears it.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from ..config import Settings
from .vault import (
    MEDS_DIR,
    iter_notes,
    now,
    parse_datetime,
    update_note,
    write_note,
)

PERIODS = ("week", "month")
PERIOD_DAYS = {"week": 7, "month": 30}
CHART_DAYS = 30
VALID_STATUSES = ("taken", "skipped")
MAX_ADHERENCE_ENTRIES = 400
TIME_OF_DAY_ORDER = ("Morning", "Midday", "Evening", "Bedtime", "Any time")


def _text(value: Any, limit: int | None = None) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _rel(vault, path) -> str:
    return str(path.relative_to(vault)).replace("\\", "/")


def _status_value(value: Any) -> str | None:
    text = _text(value).lower()
    return text if text in VALID_STATUSES else None


def _day_iso(value: Any) -> str | None:
    parsed = parse_datetime(value)
    if parsed is not None:
        return parsed.date().isoformat()
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return value.strip()
    return None


def _time_of_day(frequency: str) -> str:
    low = (frequency or "").lower()
    if any(word in low for word in ("bed", "night", "qhs", " hs")):
        return "Bedtime"
    if any(word in low for word in ("evening", "dinner", "pm")):
        return "Evening"
    if any(word in low for word in ("midday", "noon", "lunch")):
        return "Midday"
    if any(word in low for word in ("morning", "breakfast", "am")):
        return "Morning"
    return "Any time"


def _time_rank(label: str) -> int:
    try:
        return TIME_OF_DAY_ORDER.index(label)
    except ValueError:
        return len(TIME_OF_DAY_ORDER)


def _adherence_entries(meta: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Normalize stored check-ins to {date: {date, status, at?}} (last wins)."""
    entries: dict[str, dict[str, str]] = {}
    raw = meta.get("adherence")
    if not isinstance(raw, list):
        return entries
    for item in raw:
        if not isinstance(item, dict):
            continue
        day = _day_iso(item.get("date"))
        status = _status_value(item.get("status"))
        if not day or not status:
            continue
        entry = {"date": day, "status": status}
        at = parse_datetime(item.get("at"))
        if at is not None:
            entry["at"] = at.isoformat()
        entries[day] = entry
    return entries


def _is_med_note(meta: dict[str, Any]) -> bool:
    return str(meta.get("type") or "").strip().lower() != "adherence"


def _load_medications(vault) -> list[dict[str, Any]]:
    meds: list[dict[str, Any]] = []
    for path, meta, _body in iter_notes(vault, MEDS_DIR):
        if not _is_med_note(meta):
            continue
        status = _text(meta.get("status") or "active").lower()
        if status != "active":
            continue
        frequency = _text(meta.get("frequency"), 60)
        meds.append(
            {
                "id": str(meta.get("id") or path.stem),
                "name": _text(meta.get("name") or path.stem, 100),
                "dosage": _text(meta.get("dosage"), 60),
                "frequency": frequency,
                "time_of_day": _time_of_day(frequency),
                "edit_path": _rel(vault, path),
                "entries": _adherence_entries(meta),
                "started": parse_datetime(meta.get("started")),
            }
        )
    meds.sort(
        key=lambda m: (_time_rank(m["time_of_day"]), m["name"].lower(), m["id"])
    )
    return meds


def _active_on(med: dict[str, Any], day: dt.date) -> bool:
    started = med["started"]
    return started is None or started.date() <= day


def build_adherence(
    settings: Settings,
    period: str = "week",
    *,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    period_key = _text(period).lower()
    if period_key not in PERIODS:
        raise ValueError("period must be 'week' or 'month'.")
    when = (now_dt or now()).replace(microsecond=0)
    today = when.date()
    window_start = today - dt.timedelta(days=CHART_DAYS - 1)
    strip_start = today - dt.timedelta(days=PERIOD_DAYS[period_key] - 1)
    vault = settings.vault
    meds = _load_medications(vault)

    today_key = today.isoformat()
    medications: list[dict[str, Any]] = []
    for med in meds:
        entry = med["entries"].get(today_key)
        medications.append(
            {
                "id": med["id"],
                "name": med["name"],
                "dosage": med["dosage"],
                "frequency": med["frequency"],
                "time_of_day": med["time_of_day"],
                "today_status": entry["status"] if entry else None,
                "today_at": entry.get("at") if entry else None,
                "edit_path": med["edit_path"],
            }
        )

    def counts_for(day: dt.date) -> tuple[int, int, int]:
        key = day.isoformat()
        expected = sum(1 for med in meds if _active_on(med, day))
        taken = sum(
            1
            for med in meds
            if _active_on(med, day)
            and med["entries"].get(key, {}).get("status") == "taken"
        )
        skipped = sum(
            1
            for med in meds
            if _active_on(med, day)
            and med["entries"].get(key, {}).get("status") == "skipped"
        )
        return taken, skipped, expected

    days: list[dict[str, Any]] = []
    cursor = strip_start
    while cursor <= today:
        taken, skipped, expected = counts_for(cursor)
        if expected == 0:
            day_status = "none"
        elif taken >= expected:
            day_status = "complete"
        elif taken > 0 or skipped > 0:
            day_status = "partial"
        elif cursor < today:
            day_status = "missed"
        else:
            day_status = "pending"
        days.append(
            {
                "date": cursor.isoformat(),
                "status": day_status,
                "taken": taken,
                "skipped": skipped,
                "expected": expected,
            }
        )
        cursor += dt.timedelta(days=1)

    chart: list[dict[str, Any]] = []
    cursor = window_start
    while cursor <= today:
        taken, _skipped, expected = counts_for(cursor)
        percent = min(100, round(100 * taken / expected)) if expected else 0
        chart.append(
            {
                "date": cursor.isoformat(),
                "taken": taken,
                "expected": expected,
                "percent": percent,
            }
        )
        cursor += dt.timedelta(days=1)

    summaries: list[dict[str, Any]] = []
    for med in meds:
        taken = sum(
            1
            for key, entry in med["entries"].items()
            if window_start.isoformat() <= key <= today_key
            and entry["status"] == "taken"
        )
        skipped = sum(
            1
            for key, entry in med["entries"].items()
            if window_start.isoformat() <= key <= today_key
            and entry["status"] == "skipped"
        )
        started = med["started"].date() if med["started"] is not None else None
        if started is not None and started > today:
            expected_days = 0
        elif started is not None and started > window_start:
            expected_days = (today - started).days + 1
        else:
            expected_days = CHART_DAYS
        percent = (
            min(100, round(100 * taken / expected_days)) if expected_days > 0 else 0
        )
        summaries.append(
            {
                "id": med["id"],
                "name": med["name"],
                "dosage": med["dosage"],
                "frequency": med["frequency"],
                "taken": taken,
                "skipped": skipped,
                "expected": expected_days,
                "percent": percent,
                "edit_path": med["edit_path"],
            }
        )

    return {
        "generated_at": when.isoformat(),
        "today": today_key,
        "period": period_key,
        "start": strip_start.isoformat(),
        "end": today_key,
        "window_start": window_start.isoformat(),
        "medications": medications,
        "days": days,
        "chart": chart,
        "summaries": summaries,
    }


def record_checkin(
    settings: Settings,
    med_id: str,
    status: str | None,
    *,
    date_str: str | None = None,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    wanted_id = _text(med_id, 100)
    if not wanted_id:
        raise ValueError("med_id is required.")
    if status is None:
        next_status: str | None = None
    else:
        next_status = _status_value(status)
        if next_status is None:
            raise ValueError("status must be 'taken', 'skipped' or null.")

    when = (now_dt or now()).replace(microsecond=0)
    if date_str is not None:
        day_iso = _day_iso(date_str)
        if day_iso is None:
            raise ValueError("date must be YYYY-MM-DD.")
        day = dt.date.fromisoformat(day_iso)
    else:
        day = when.date()
    if day > when.date():
        raise ValueError("date cannot be in the future.")

    found: tuple[Any, dict[str, Any], str] | None = None
    for path, meta, body in iter_notes(settings.vault, MEDS_DIR):
        if not _is_med_note(meta):
            continue
        if str(meta.get("id") or path.stem) == wanted_id:
            found = (path, meta, body)
            break
    if found is None:
        raise LookupError(f"Medication not found: {wanted_id}")
    path, meta, body = found
    name = _text(meta.get("name") or path.stem, 100)
    med_status = _text(meta.get("status") or "active").lower()
    if med_status != "active":
        raise ValueError(f"Medication is not active: {name}")

    entries = _adherence_entries(meta)
    if next_status is None:
        entries.pop(day.isoformat(), None)
    else:
        entries[day.isoformat()] = {
            "date": day.isoformat(),
            "status": next_status,
            "at": when.isoformat(),
        }
    ordered = [entries[key] for key in sorted(entries)]
    if len(ordered) > MAX_ADHERENCE_ENTRIES:
        ordered = ordered[-MAX_ADHERENCE_ENTRIES:]

    if ordered:
        update_note(path, {"adherence": ordered})
    elif "adherence" in meta:
        meta.pop("adherence", None)
        write_note(path, meta, body)

    return {
        "med_id": wanted_id,
        "name": name,
        "date": day.isoformat(),
        "status": next_status,
    }
