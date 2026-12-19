"""Read-only ICS parsing to keep provider last_visit / next_visit in sync.

Supported ICS subset (deliberately basic, bounded):
- DTSTART/DTEND as DATE, floating local datetime, UTC (``Z``), or with
  ``TZID=`` (converted via zoneinfo to local naive time; unknown TZID falls
  back to floating local).
- RRULE FREQ=DAILY/WEEKLY/MONTHLY with INTERVAL, COUNT, UNTIL, and BYDAY
  for WEEKLY. Expansion is bounded (occurrence + iteration caps and a
  horizon around today) so a hostile/ancient calendar cannot hang import.
  Monthly repeats keep the day-of-month, skipping months without that day
  (Jan 31 -> no Feb occurrence). EXDATE exclusions are honoured, as are
  cancelled RECURRENCE-ID overrides for a series.
- STATUS:CANCELLED events are ignored.
- Provider matching is strict: full name, reversed full name, or
  title+last-name ("Dr Smith"). Last-name-only never matches, and an event
  matching more than one provider is skipped as ambiguous (logged).
- last_visit only ever moves forward (a stale ICS cannot regress it);
  next_visit is the earliest future matched event, and a past next_visit
  is cleared when no future event replaces it.

Provider notes are written through vault.update_note (the vault's public
write API).
"""
from __future__ import annotations

import calendar as _calendar
import datetime as dt
import logging
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import Settings
from .vault import PROVIDERS_DIR, iter_notes, now, parse_datetime, update_note

log = logging.getLogger(__name__)

_MAX_OCCURRENCES = 1000
_MAX_ITERATIONS = 10000
_HORIZON_PAST = dt.timedelta(days=5 * 366)
_HORIZON_FUTURE = dt.timedelta(days=2 * 366)
_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_TITLES = {"dr", "doctor", "md", "do", "np", "pa", "dds", "phd", "rn"}


def unfold_ics(text: str) -> list[str]:
    lines: list[str] = []
    for raw in (text or "").splitlines():
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw.rstrip("\r"))
    return lines


def _to_local_naive(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _parse_value_dt(value: str, params: dict[str, str]) -> dt.datetime | None:
    """Parse an ICS date/datetime to local naive. Floating = local."""
    value = (value or "").strip()
    if not value:
        return None
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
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
        return _to_local_naive(out.replace(tzinfo=dt.timezone.utc))
    tzid = (params.get("TZID") or "").strip().strip('"')
    if tzid:
        try:
            return _to_local_naive(out.replace(tzinfo=ZoneInfo(tzid)))
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            log.warning("unknown TZID %r; treating event time as floating local", tzid)
    return out


def _parse_rrule(value: str) -> dict[str, str]:
    rule: dict[str, str] = {}
    for part in (value or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            rule[k.strip().upper()] = v.strip()
    return rule


def _add_months(base: dt.datetime, months: int) -> dt.datetime | None:
    month_index = base.year * 12 + (base.month - 1) + months
    year, month = divmod(month_index, 12)
    month += 1
    if base.day > _calendar.monthrange(year, month)[1]:
        return None  # e.g. Jan 31 monthly: no February occurrence
    return base.replace(year=year, month=month)


def expand_rrule(
    start: dt.datetime,
    rrule_value: str,
    *,
    exdates: set[dt.datetime] | None = None,
    now_dt: dt.datetime | None = None,
) -> list[dt.datetime]:
    """Expand a basic RRULE from ``start`` (bounded; see module docstring)."""
    rule = _parse_rrule(rrule_value)
    freq = rule.get("FREQ", "").upper()
    if freq not in {"DAILY", "WEEKLY", "MONTHLY"}:
        return [start] if start not in (exdates or set()) else []
    try:
        interval = max(1, int(rule.get("INTERVAL", "1")))
    except ValueError:
        interval = 1
    count: int | None = None
    if rule.get("COUNT"):
        try:
            count = max(0, int(rule["COUNT"]))
        except ValueError:
            count = None
    until: dt.datetime | None = None
    until_is_date = False
    if rule.get("UNTIL"):
        raw_until = rule["UNTIL"].strip()
        until_is_date = bool(re.fullmatch(r"\d{8}", raw_until))
        until = _parse_value_dt(raw_until, {})
    reference = now_dt or now()
    horizon_end = max(reference + _HORIZON_FUTURE, start)
    horizon_start = reference - _HORIZON_PAST
    exdates = exdates or set()

    def _until_ok(occ: dt.datetime) -> bool:
        if until is None:
            return True
        if until_is_date:
            return occ.date() <= until.date()
        return occ <= until

    occurrences: list[dt.datetime] = []
    generated = 0  # COUNT counts generated occurrences, before EXDATE removal

    def _emit(occ: dt.datetime) -> bool:
        """Record one generated occurrence. False = stop expanding."""
        nonlocal generated
        if not _until_ok(occ):
            return False
        generated += 1
        if count is not None and generated > count:
            return False
        if horizon_start <= occ <= horizon_end and occ not in exdates:
            occurrences.append(occ)
        return len(occurrences) < _MAX_OCCURRENCES and occ <= horizon_end

    iterations = 0
    if freq == "DAILY":
        step = 0
        while iterations < _MAX_ITERATIONS:
            iterations += 1
            occ = start + dt.timedelta(days=interval * step)
            step += 1
            if occ > horizon_end and (count is None or generated >= (count or 0)):
                break
            if not _emit(occ):
                break
    elif freq == "WEEKLY":
        byday = [
            _WEEKDAYS[d.strip().upper()[-2:]]
            for d in rule.get("BYDAY", "").split(",")
            if d.strip().upper()[-2:] in _WEEKDAYS
        ]
        days = sorted(set(byday)) or [start.weekday()]
        first_monday = (start - dt.timedelta(days=start.weekday())).replace(
            hour=start.hour, minute=start.minute, second=start.second, microsecond=0
        )
        week = 0
        done = False
        while not done and iterations < _MAX_ITERATIONS:
            monday = first_monday + dt.timedelta(weeks=interval * week)
            week += 1
            if monday > horizon_end + dt.timedelta(days=7):
                break
            for day in days:
                iterations += 1
                occ = monday + dt.timedelta(days=day)
                if occ < start:
                    continue
                if not _emit(occ):
                    done = True
                    break
    else:  # MONTHLY
        step = 0
        while iterations < _MAX_ITERATIONS:
            iterations += 1
            occ = _add_months(start, interval * step)
            step += 1
            probe = _add_months(start.replace(day=1), interval * (step - 1))
            if probe is not None and probe > horizon_end and occ is None:
                break
            if occ is None:
                continue  # invalid date (e.g. Feb 31): not an occurrence
            if occ > horizon_end and count is None:
                break
            if not _emit(occ):
                break
    return occurrences


def parse_ics(text: str, *, now_dt: dt.datetime | None = None) -> list[dict[str, Any]]:
    """Parse ICS into expanded, non-cancelled events (local naive starts)."""
    raw_events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in unfold_ics(text):
        if line == "BEGIN:VEVENT":
            current = {"exdates": set()}
            continue
        if line == "END:VEVENT":
            if current is not None and current.get("start") is not None:
                raw_events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_part, value = line.split(":", 1)
        parts = name_part.split(";")
        key = parts[0].upper()
        params: dict[str, str] = {}
        for p in parts[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                # Preserve value case: TZID=America/Los_Angeles is case-sensitive.
                params[k.upper()] = v.strip().strip('"')
        if key == "SUMMARY":
            current["summary"] = value.replace("\\,", ",").replace("\\n", " ").strip()
        elif key == "DTSTART":
            current["start"] = _parse_value_dt(value, params)
        elif key == "DTEND":
            current["end"] = _parse_value_dt(value, params)
        elif key == "UID":
            current["uid"] = value.strip()
        elif key == "STATUS":
            current["status"] = value.strip().upper()
        elif key == "RRULE":
            current["rrule"] = value.strip()
        elif key == "RECURRENCE-ID":
            current["recurrence_id"] = _parse_value_dt(value, params)
        elif key == "EXDATE":
            for piece in value.split(","):
                parsed = _parse_value_dt(piece, params)
                if parsed is not None:
                    current["exdates"].add(parsed)

    # Overrides (cancelled or moved) remove that occurrence from their
    # series; a moved override is then kept as its own event below.
    override_exclusions: dict[str, set[dt.datetime]] = {}
    for event in raw_events:
        if event.get("recurrence_id") is not None and event.get("uid"):
            override_exclusions.setdefault(str(event["uid"]), set()).add(event["recurrence_id"])

    events: list[dict[str, Any]] = []
    for event in raw_events:
        if event.get("status") == "CANCELLED":
            continue
        exdates = set(event.get("exdates") or set())
        exdates |= override_exclusions.get(str(event.get("uid") or ""), set())
        if event.get("recurrence_id") is not None and not event.get("rrule"):
            # A moved/edited single occurrence: keep it as its own event
            # (its series occurrence is excluded above; cancelled overrides
            # were already filtered out).
            starts = [event["start"]]
        elif event.get("rrule"):
            starts = expand_rrule(event["start"], event["rrule"], exdates=exdates, now_dt=now_dt)
        else:
            starts = [event["start"]] if event["start"] not in exdates else []
        duration = None
        if event.get("end") is not None:
            duration = event["end"] - event["start"]
        for start in starts:
            events.append(
                {
                    "summary": event.get("summary", ""),
                    "start": start,
                    "end": start + duration if duration is not None else None,
                    "uid": event.get("uid"),
                }
            )
    events.sort(key=lambda e: e["start"])
    return events


def _normalize_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    return re.sub(r"\s+", " ", n).strip()


def _provider_tokens(provider_name: str) -> list[str]:
    return [t for t in _normalize_name(provider_name).split() if t not in _TITLES]


def _summary_matches_provider(summary: str, provider_name: str) -> bool:
    """Strict match: full name, reversed full name, or title+last-name.

    Last-name-only ("Smith appointment") never matches — too ambiguous.
    """
    s_tokens = _normalize_name(summary).split()
    p_tokens = _provider_tokens(provider_name)
    if not s_tokens or not p_tokens:
        return False
    s = " " + " ".join(s_tokens) + " "
    if len(p_tokens) >= 2:
        if f" {' '.join(p_tokens)} " in s:
            return True
        if f" {' '.join(reversed(p_tokens))} " in s:
            return True
    last = p_tokens[-1]
    return any(
        s_tokens[i] in {"dr", "doctor"} and s_tokens[i + 1] == last
        for i in range(len(s_tokens) - 1)
    )


def _as_date(value: Any) -> dt.date | None:
    parsed = parse_datetime(value)
    return parsed.date() if parsed else None


def apply_events(
    settings: Settings,
    events: list[dict[str, Any]],
    *,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    """Apply parsed calendar events to providers with the strict matcher."""
    today = now_dt or now()

    providers: list[tuple[Path, dict, str]] = []
    for path, meta, _body in iter_notes(settings.vault, PROVIDERS_DIR):
        name = str(meta.get("name") or "")
        if name:
            providers.append((path, meta, name))

    # An event matching several providers (e.g. "Dr Smith" with two Smiths)
    # is ambiguous: skip it for everyone rather than guessing.
    matched_by_provider: dict[Path, list[dict[str, Any]]] = {path: [] for path, _m, _n in providers}
    skipped_ambiguous = 0
    for event in events:
        summary = str(event.get("summary") or "")
        hits = [path for path, _meta, name in providers if _summary_matches_provider(summary, name)]
        if len(hits) > 1:
            skipped_ambiguous += 1
            log.warning(
                "calendar event %r matches %d providers; skipping as ambiguous",
                summary,
                len(hits),
            )
            continue
        if hits:
            matched_by_provider[hits[0]].append(event)

    updated: list[dict[str, Any]] = []
    for path, meta, _name in providers:
        matched = matched_by_provider.get(path, [])
        past = [e["start"] for e in matched if e["start"] < today]
        future = sorted(e["start"] for e in matched if e["start"] >= today)

        updates: dict[str, Any] = {}
        if past:
            latest = max(past).date()
            existing_last = _as_date(meta.get("last_visit"))
            if existing_last is None or latest > existing_last:
                updates["last_visit"] = latest  # only ever moves forward
        if future:
            updates["next_visit"] = future[0].date()
        else:
            existing_next = _as_date(meta.get("next_visit"))
            if existing_next is not None and existing_next < today.date():
                updates["next_visit"] = None  # stale past appointment: clear
        if updates:
            update_note(path, updates)
            updated.append(
                {
                    "path": str(path),
                    **{k: (v.isoformat() if v is not None else None) for k, v in updates.items()},
                }
            )

    return {
        "events": len(events),
        "providers_updated": len(updated),
        "updated": updated,
        "skipped_ambiguous": skipped_ambiguous,
    }


def apply_calendar(
    settings: Settings,
    ics_text: str | None = None,
    *,
    now_dt: dt.datetime | None = None,
) -> dict[str, Any]:
    """Parse ICS (given text or settings.calendar_file) and update provider dates."""
    if ics_text is None:
        cal = settings.calendar_file
        if cal is None or not Path(cal).exists():
            return {"events": 0, "providers_updated": 0, "updated": [], "error": "No calendar ICS configured"}
        ics_text = Path(cal).read_text(encoding="utf-8", errors="replace")

    today = now_dt or now()
    events = parse_ics(ics_text, now_dt=today)
    return apply_events(settings, events, now_dt=today)


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def build_visits_ics(
    settings: Settings, *, now_dt: dt.datetime | None = None
) -> tuple[str, int]:
    """Build a read-only ICS of provider last/next visits, entirely locally.

    One all-day VEVENT is emitted for each provider's next_visit and
    last_visit in 05_Providers/ (skipping missing/invalid dates and providers
    without a name). Each event's summary includes the provider name so the
    file can be re-imported through the same strict matcher. No network call
    is made. Returns (ics_text, event_count).
    """
    stamp = (now_dt or now()).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//HealthVault//Provider Visits//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:HealthVault provider visits",
    ]
    count = 0
    for path, meta, _body in iter_notes(settings.vault, PROVIDERS_DIR):
        name = str(meta.get("name") or "").strip()
        if not name:
            continue
        provider_id = str(meta.get("id") or path.stem)
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", provider_id).strip("-") or "provider"
        for field, kind in (("next_visit", "next visit"), ("last_visit", "last visit")):
            parsed = parse_datetime(meta.get(field))
            if parsed is None:
                continue
            day = parsed.date()
            uid = f"healthvault-{safe_id}-{field}-{day:%Y%m%d}@healthvault.local"
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:{uid}",
                    f"DTSTAMP:{stamp}",
                    f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                    f"DTEND;VALUE=DATE:{(day + dt.timedelta(days=1)):%Y%m%d}",
                    f"SUMMARY:{_ics_escape(f'{name} — {kind}')}",
                    f"DESCRIPTION:{_ics_escape(f'Exported from HealthVault: {name} ({kind}).')}",
                    "END:VEVENT",
                ]
            )
            count += 1
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n", count
