"""Medication adherence (/api/adherence) — local vault frontmatter check-ins."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.services import adherence as adherence_service
from app.services import vault as v

TOKEN = "adherence-token-0123456789abcdef"


def _seed(settings) -> None:
    v.write_note(
        settings.vault / "02_Medications" / "test-med.md",
        {
            "id": "med_001",
            "type": "medication",
            "name": "TestMed",
            "dosage": "25mg",
            "frequency": "Daily AM",
            "status": "active",
            "started": dt.date(2026, 6, 1),
            "changelog": [],
            "adherence": [
                {"date": "2026-12-15", "status": "skipped", "at": "2026-12-15T08:00:00"},
                {"date": "2026-12-16", "status": "taken", "at": "2026-12-16T08:05:00"},
                {"date": "2026-12-10", "status": "taken", "at": "2026-12-10T08:00:00"},
                {"date": "2026-12-17", "status": "taken", "at": "2026-12-17T07:55:00"},
            ],
        },
        "Med body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "evening-med.md",
        {
            "id": "med_002",
            "type": "medication",
            "name": "EveningMed",
            "dosage": "10mg",
            "frequency": "Daily PM",
            "status": "active",
            "started": dt.date(2026, 12, 16),
            "changelog": [],
            "adherence": [
                {"date": "2026-12-16", "status": "taken", "at": "2026-12-16T20:00:00"},
            ],
        },
        "Evening med body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "old-med.md",
        {
            "id": "med_003",
            "type": "medication",
            "name": "OldMed",
            "dosage": "5mg",
            "frequency": "Daily",
            "status": "discontinued",
            "started": dt.date(2025, 1, 1),
            "changelog": [],
        },
        "Old med body",
    )


def test_build_adherence_today_strip_chart_and_summaries(settings):
    _seed(settings)
    now = dt.datetime(2026, 12, 17, 12, 0)

    data = adherence_service.build_adherence(settings, period="week", now_dt=now)
    assert data["today"] == "2026-12-17"
    assert data["period"] == "week"
    assert data["start"] == "2026-12-11"
    assert data["end"] == "2026-12-17"
    assert data["window_start"] == "2026-11-18"
    assert data["generated_at"] == "2026-12-17T12:00:00"

    # Active medications only, ordered morning then evening with time-of-day labels.
    meds = data["medications"]
    assert [m["name"] for m in meds] == ["TestMed", "EveningMed"]
    assert [m["time_of_day"] for m in meds] == ["Morning", "Evening"]
    assert meds[0]["today_status"] == "taken"
    assert meds[0]["today_at"] == "2026-12-17T07:55:00"
    assert meds[0]["edit_path"] == "02_Medications/test-med.md"
    assert meds[1]["today_status"] is None

    # Calendar strip: 7 days for week, completed / partial / missed / today.
    days = data["days"]
    assert len(days) == 7
    assert days[0]["date"] == "2026-12-11"
    assert days[-1]["date"] == "2026-12-17"
    by_date = {d["date"]: d for d in days}
    assert by_date["2026-12-16"]["status"] == "complete"
    assert by_date["2026-12-16"]["taken"] == 2
    assert by_date["2026-12-15"]["status"] == "partial"
    assert by_date["2026-12-15"]["skipped"] == 1
    assert by_date["2026-12-14"]["status"] == "missed"
    assert by_date["2026-12-17"]["status"] == "partial"

    # 30-day chart always covers the last 30 days, oldest first.
    chart = data["chart"]
    assert len(chart) == 30
    assert chart[0]["date"] == "2026-11-18"
    assert chart[-1]["date"] == "2026-12-17"
    chart_by_date = {c["date"]: c for c in chart}
    assert chart_by_date["2026-12-16"]["percent"] == 100
    assert chart_by_date["2026-12-17"]["percent"] == 50
    assert chart_by_date["2026-12-15"]["percent"] == 0

    # Per-medication 30-day summaries (started date shrinks expected days).
    summaries = {s["name"]: s for s in data["summaries"]}
    assert set(summaries) == {"TestMed", "EveningMed"}
    assert summaries["TestMed"]["taken"] == 3
    assert summaries["TestMed"]["skipped"] == 1
    assert summaries["TestMed"]["expected"] == 30
    assert summaries["TestMed"]["percent"] == 10
    assert summaries["EveningMed"]["taken"] == 1
    assert summaries["EveningMed"]["expected"] == 2
    assert summaries["EveningMed"]["percent"] == 50

    month = adherence_service.build_adherence(settings, period="month", now_dt=now)
    assert month["start"] == "2026-11-18"
    assert len(month["days"]) == 30
    assert month["days"][0]["date"] == "2026-11-18"

    with pytest.raises(ValueError):
        adherence_service.build_adherence(settings, period="year", now_dt=now)


def test_record_checkin_writes_frontmatter_and_toggles(settings):
    _seed(settings)
    now = dt.datetime(2026, 12, 17, 12, 0)
    med_path = settings.vault / "02_Medications" / "test-med.md"

    recorded = adherence_service.record_checkin(
        settings, "med_001", "taken", now_dt=now
    )
    assert recorded == {
        "med_id": "med_001",
        "name": "TestMed",
        "date": "2026-12-17",
        "status": "taken",
    }
    meta, body = v.read_note(med_path)
    assert body.strip() == "Med body"
    entries = {e["date"]: e for e in meta["adherence"]}
    assert entries["2026-12-17"]["status"] == "taken"
    assert entries["2026-12-17"]["at"] == "2026-12-17T12:00:00"
    assert len(meta["adherence"]) == 4  # one entry per day, replaced in place

    # A second status for the same day replaces it instead of duplicating.
    adherence_service.record_checkin(
        settings, "med_001", "skipped", date_str="2026-12-17", now_dt=now
    )
    meta, _body = v.read_note(med_path)
    entries = {e["date"]: e for e in meta["adherence"]}
    assert entries["2026-12-17"]["status"] == "skipped"
    assert len(meta["adherence"]) == 4

    # A past day can be back-filled.
    adherence_service.record_checkin(
        settings, "med_001", "taken", date_str="2026-12-14", now_dt=now
    )
    meta, _body = v.read_note(med_path)
    assert [e["date"] for e in meta["adherence"]] == sorted(
        e["date"] for e in meta["adherence"]
    )
    assert "2026-12-14" in {e["date"] for e in meta["adherence"]}

    # status None clears a day; clearing every day removes the key.
    for day in [e["date"] for e in meta["adherence"]]:
        cleared = adherence_service.record_checkin(
            settings, "med_001", None, date_str=day, now_dt=now
        )
        assert cleared["status"] is None
    meta, body = v.read_note(med_path)
    assert "adherence" not in meta
    assert body.strip() == "Med body"

    with pytest.raises(LookupError):
        adherence_service.record_checkin(settings, "med_missing", "taken", now_dt=now)
    with pytest.raises(ValueError):
        adherence_service.record_checkin(settings, "med_003", "taken", now_dt=now)
    with pytest.raises(ValueError):
        adherence_service.record_checkin(settings, "med_001", "maybe", now_dt=now)
    with pytest.raises(ValueError):
        adherence_service.record_checkin(
            settings, "med_001", "taken", date_str="2026-12-18", now_dt=now
        )
    with pytest.raises(ValueError):
        adherence_service.record_checkin(
            settings, "med_001", "taken", date_str="17-12-2026", now_dt=now
        )


def test_adherence_api_roundtrip_validation_and_auth(monkeypatch, settings, api_client):
    _seed(settings)
    today = dt.datetime.now().date().isoformat()

    default = api_client.get("/api/adherence")
    assert default.status_code == 200
    data = default.json()
    assert data["period"] == "week"
    assert len(data["days"]) == 7
    assert len(data["chart"]) == 30
    assert [m["name"] for m in data["medications"]] == ["TestMed", "EveningMed"]

    month = api_client.get("/api/adherence", params={"period": "month"})
    assert month.status_code == 200 and len(month.json()["days"]) == 30
    assert api_client.get("/api/adherence", params={"period": "year"}).status_code == 400

    before = {m["id"]: m["today_status"] for m in data["medications"]}
    next_status = "skipped" if before.get("med_001") == "taken" else "taken"
    posted = api_client.post(
        "/api/adherence/checkin",
        json={"med_id": "med_001", "status": next_status, "date": today},
    )
    assert posted.status_code == 200
    assert posted.json()["status"] == next_status
    after = api_client.get("/api/adherence").json()
    med = {m["id"]: m for m in after["medications"]}["med_001"]
    assert med["today_status"] == next_status
    assert after["chart"][-1]["date"] == today
    if next_status == "taken":
        assert after["chart"][-1]["taken"] >= 1

    cleared = api_client.post(
        "/api/adherence/checkin",
        json={"med_id": "med_001", "status": None, "date": today},
    )
    assert cleared.status_code == 200 and cleared.json()["status"] is None
    cleared_med = {
        m["id"]: m for m in api_client.get("/api/adherence").json()["medications"]
    }["med_001"]
    assert cleared_med["today_status"] is None
    assert (
        api_client.post(
            "/api/adherence/checkin",
            json={"med_id": "med_missing", "status": "taken", "date": today},
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/adherence/checkin",
            json={"med_id": "med_001", "status": "maybe", "date": today},
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/adherence/checkin",
            json={"med_id": "med_001", "status": "taken", "date": "2099-01-01"},
        ).status_code
        == 400
    )
    assert (
        api_client.post("/api/adherence/checkin", json={"status": "taken"}).status_code
        == 422
    )

    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        assert client.get("/api/adherence").status_code == 401
        assert (
            client.post(
                "/api/adherence/checkin",
                json={"med_id": "med_001", "status": "taken"},
            ).status_code
            == 401
        )
        ok = client.get("/api/adherence", headers={"X-HealthVault-Token": TOKEN})
        assert ok.status_code == 200 and ok.json()["period"] == "week"

        sign = client.post("/api/auth/session", json={"token": TOKEN})
        assert sign.status_code == 200
        assert client.get("/api/adherence").status_code == 200
        assert (
            client.post(
                "/api/adherence/checkin",
                json={"med_id": "med_001", "status": "taken", "date": today},
            ).status_code
            == 200
        )
