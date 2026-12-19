"""Read-only local export of provider visit dates as an all-day .ics file."""
from __future__ import annotations

import datetime as dt
import re

from fastapi.testclient import TestClient

from app.services import calendar_sync
from app.services import vault as v

TOKEN = "export-token-0123456789abcdef"


def _seed(settings) -> None:
    v.write_note(
        settings.vault / "05_Providers" / "dr-jane-smith.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2026, 9, 14),
            "next_visit": dt.date(2026, 12, 22),
            "focus_areas": ["neurological"],
        },
        "Notes",
    )
    v.write_note(
        settings.vault / "05_Providers" / "dr-alex-smith.md",
        {
            "id": "prov_002",
            "type": "provider",
            "name": "Dr. Alex Smith",
            "specialty": "Cardiology",
            "next_visit": dt.date(2026, 11, 1),
            "focus_areas": ["cardiovascular"],
        },
        "Notes",
    )
    v.write_note(
        settings.vault / "05_Providers" / "no-dates.md",
        {
            "id": "prov_003",
            "type": "provider",
            "name": "Dr. No Dates",
            "specialty": "Dermatology",
            "focus_areas": [],
        },
        "Notes",
    )
    # Commas in a provider name must be escaped in ICS values.
    v.write_note(
        settings.vault / "05_Providers" / "dr-jamie-rivera-jr.md",
        {
            "id": "prov_004",
            "type": "provider",
            "name": "Dr. Jamie Rivera, Jr.",
            "specialty": "Neurology",
            "next_visit": dt.date(2027, 1, 5),
            "focus_areas": [],
        },
        "Notes",
    )


def _events(ics: str) -> list[str]:
    return re.findall(r"BEGIN:VEVENT\r\n(.*?)END:VEVENT", ics, flags=re.DOTALL)


def test_builds_all_day_events_for_last_and_next_visits(settings):
    _seed(settings)
    ics, count = calendar_sync.build_visits_ics(
        settings, now_dt=dt.datetime(2026, 12, 17, 12, 0)
    )

    # Jane: next + last; Alex: next; no-dates: none; Smith Jr.: next.
    assert count == 4
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert "BEGIN:VCALENDAR" in ics and "END:VCALENDAR" in ics

    events = _events(ics)
    assert len(events) == 4
    uids: set[str] = set()
    for block in events:
        assert "DTSTART;VALUE=DATE:" in block
        assert "DTEND;VALUE=DATE:" in block
        assert "SUMMARY:" in block
        assert "DTSTAMP:20261217T120000Z" in block
        uid_line = next(line for line in block.split("\r\n") if line.startswith("UID:"))
        uid = uid_line[len("UID:") :]
        assert " " not in uid
        uids.add(uid)
        start = re.search(r"DTSTART;VALUE=DATE:(\d{8})", block).group(1)
        end = re.search(r"DTEND;VALUE=DATE:(\d{8})", block).group(1)
        start_date = dt.datetime.strptime(start, "%Y%m%d").date()
        end_date = dt.datetime.strptime(end, "%Y%m%d").date()
        assert end_date == start_date + dt.timedelta(days=1)  # all-day, exclusive end
    assert len(uids) == 4

    # Provider names are in summaries (so re-import hits the strict matcher);
    # commas are escaped in the ICS and unescaped by the parser.
    assert "SUMMARY:Dr. Jane Smith — next visit" in ics
    assert "SUMMARY:Dr. Jane Smith — last visit" in ics
    assert "SUMMARY:Dr. Alex Smith — next visit" in ics
    assert "SUMMARY:Dr. Jamie Rivera\\, Jr. — next visit" in ics
    assert "Dr. No Dates" not in ics

    parsed = calendar_sync.parse_ics(ics, now_dt=dt.datetime(2026, 10, 1, 12, 0))
    assert len(parsed) == 4
    summaries = {e["summary"] for e in parsed}
    assert "Dr. Jamie Rivera, Jr. — next visit" in summaries


def test_exported_ics_round_trips_through_the_import_matcher(settings):
    _seed(settings)
    ics, count = calendar_sync.build_visits_ics(settings)
    assert count == 4

    # Clear provider visit dates, then re-import the exported file.
    for slug in ("dr-jane-smith", "dr-alex-smith", "dr-jamie-rivera-jr"):
        path = settings.vault / "05_Providers" / f"{slug}.md"
        meta, body = v.read_note(path)
        meta.pop("last_visit", None)
        meta.pop("next_visit", None)
        v.write_note(path, meta, body)

    result = calendar_sync.apply_calendar(
        settings, ics, now_dt=dt.datetime(2026, 10, 1, 12, 0)
    )
    assert result["providers_updated"] == 3
    assert result["skipped_ambiguous"] == 0

    jane, _ = v.read_note(settings.vault / "05_Providers" / "dr-jane-smith.md")
    alex, _ = v.read_note(settings.vault / "05_Providers" / "dr-alex-smith.md")
    jr, _ = v.read_note(settings.vault / "05_Providers" / "dr-jamie-rivera-jr.md")
    assert str(jane["last_visit"])[:10] == "2026-09-14"
    assert str(jane["next_visit"])[:10] == "2026-12-22"
    assert str(alex["next_visit"])[:10] == "2026-11-01"
    assert str(jr["next_visit"])[:10] == "2027-01-05"


def test_export_endpoint_returns_ics_and_respects_auth(monkeypatch, settings, api_client):
    _seed(settings)
    resp = api_client.get("/api/calendar/export/visits.ics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/calendar")
    assert "healthvault-visits.ics" in resp.headers["content-disposition"]
    assert resp.headers["x-healthvault-visit-events"] == "4"
    assert resp.text.startswith("BEGIN:VCALENDAR")
    assert resp.text.count("BEGIN:VEVENT") == 4

    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        assert client.get("/api/calendar/export/visits.ics").status_code == 401
        ok = client.get(
            "/api/calendar/export/visits.ics",
            headers={"X-HealthVault-Token": TOKEN},
        )
        assert ok.status_code == 200 and ok.text.count("BEGIN:VEVENT") == 4

        sign = client.post("/api/auth/session", json={"token": TOKEN})
        assert sign.status_code == 200
        assert client.get("/api/calendar/export/visits.ics").status_code == 200


def test_export_with_no_provider_dates_is_a_valid_empty_calendar(settings):
    v.write_note(
        settings.vault / "05_Providers" / "no-dates.md",
        {
            "id": "prov_003",
            "type": "provider",
            "name": "Dr. No Dates",
            "specialty": "Dermatology",
            "focus_areas": [],
        },
        "Notes",
    )
    ics, count = calendar_sync.build_visits_ics(settings)
    assert count == 0
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert "BEGIN:VEVENT" not in ics
