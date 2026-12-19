"""GET /api/timeline — local symptom/severity/medication-change timeline."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app.services import graph_store
from app.services import timeline as timeline_service
from app.services import vault as v

TOKEN = "timeline-token-0123456789abcdef"


def _seed(settings, now: dt.datetime) -> None:
    def write_symptom(name: str, ident: str, when: dt.datetime, severity, description: str):
        v.write_note(
            settings.vault / "01_Symptoms" / name,
            {
                "id": ident,
                "type": "symptom",
                "date": when,
                "severity": severity,
                "body_systems": ["neurological"],
                "raw_description": description,
                "clinical_terms": [
                    {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
                ],
                "related_media": [],
                "related_meds": [],
                "related_research": [],
                "status": "processed",
            },
            "Body text for the note.",
        )

    write_symptom("recent.md", "sym_recent", now - dt.timedelta(days=16), 6, "Tingling in left fingers")
    write_symptom("mid.md", "sym_mid", now - dt.timedelta(days=120), 4, "Flushed cheeks after lunch")
    write_symptom("old.md", "sym_old", now - dt.timedelta(days=250), 3, "Older headache before the window")
    write_symptom("unrated.md", "sym_unrated", now - dt.timedelta(days=10), None, "Unrated symptom")
    v.write_note(
        settings.vault / "02_Medications" / "test-med.md",
        {
            "id": "med_001",
            "type": "medication",
            "name": "TestMed",
            "dosage": "25mg",
            "frequency": "Daily AM",
            "status": "active",
            "started": now - dt.timedelta(days=400),
            "changelog": [
                {
                    "date": now - dt.timedelta(days=40),
                    "change": "Increased from 10mg to 25mg",
                    "reason": "Partial symptom relief",
                },
                {
                    "date": now - dt.timedelta(days=300),
                    "change": "Started at 10mg",
                    "reason": "Baseline",
                },
            ],
        },
        "Med body.",
    )
    v.write_note(
        settings.vault / "04_Research" / "study.md",
        {
            "id": "res_001",
            "type": "research",
            "url": "https://example.org/study",
            "title": "Tingling study",
            "date": now - dt.timedelta(days=5),
            "status": "captured",
        },
        "Research body.",
    )


def _seed_api_vault(settings) -> None:
    now = dt.datetime.now().replace(microsecond=0)
    v.write_note(
        settings.vault / "01_Symptoms" / "recent.md",
        {
            "id": "sym_recent",
            "type": "symptom",
            "date": now - dt.timedelta(days=10),
            "severity": 6,
            "raw_description": "Tingling in left fingers",
            "clinical_terms": [],
            "related_media": [],
            "related_meds": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "mid.md",
        {
            "id": "sym_mid",
            "type": "symptom",
            "date": now - dt.timedelta(days=120),
            "severity": 4,
            "raw_description": "Flushed cheeks",
            "clinical_terms": [],
            "related_media": [],
            "related_meds": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "old.md",
        {
            "id": "sym_old",
            "type": "symptom",
            "date": now - dt.timedelta(days=200),
            "severity": 3,
            "raw_description": "Old headache",
            "clinical_terms": [],
            "related_media": [],
            "related_meds": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "test-med.md",
        {
            "id": "med_001",
            "type": "medication",
            "name": "TestMed",
            "dosage": "25mg",
            "status": "active",
            "started": now - dt.timedelta(days=400),
            "changelog": [
                {
                    "date": now - dt.timedelta(days=30),
                    "change": "Increased to 25mg",
                    "reason": "Relief",
                }
            ],
        },
        "Med body",
    )


def test_timeline_filters_by_range_and_builds_chart_data(settings):
    now = dt.datetime(2026, 12, 17, 12, 0)
    _seed(settings, now)

    six = timeline_service.build_timeline(settings, 6, now_dt=now)
    assert six["months"] == 6
    assert six["start"] == "2026-06-17T12:00:00"
    assert six["end"] == "2026-12-17T12:00:00"
    # recent, mid and unrated symptoms; one in-range medication change.
    assert six["symptom_count"] == 3
    assert six["medication_change_count"] == 1
    assert len(six["entries"]) == 4
    # Chronological order (oldest first).
    assert [e["date"] for e in six["entries"]] == sorted(e["date"] for e in six["entries"])
    types = [e["type"] for e in six["entries"]]
    assert "symptom" in types and "medication" in types
    # Severity points only for rated symptoms, ascending.
    assert [p["severity"] for p in six["severity_points"]] == [4, 6]
    assert [p["date"] for p in six["severity_points"]] == sorted(
        p["date"] for p in six["severity_points"]
    )
    assert len(six["medication_markers"]) == 1
    assert "Increased from 10mg to 25mg" in six["medication_markers"][0]["label"]
    # Research notes are not part of the timeline.
    assert all(e["type"] in {"symptom", "medication"} for e in six["entries"])

    three = timeline_service.build_timeline(settings, 3, now_dt=now)
    # Last 3 months: recent + unrated symptoms and the in-range med change.
    assert three["start"] == "2026-09-17T12:00:00"
    assert three["symptom_count"] == 2
    assert three["medication_change_count"] == 1
    assert three["severity_points"] == [
        {"id": "sym_recent", "date": "2026-12-01T12:00:00", "severity": 6}
    ]

    twelve = timeline_service.build_timeline(settings, 12, now_dt=now)
    assert twelve["symptom_count"] == 4  # includes the 250-day-old symptom
    assert twelve["medication_change_count"] == 2  # both changes are within 12 months
    assert {e["id"] for e in twelve["entries"]} >= {"sym_old", "sym_recent"}

    with pytest.raises(ValueError):
        timeline_service.build_timeline(settings, 4, now_dt=now)


def test_timeline_entries_and_ids_open_in_the_graph(settings):
    now = dt.datetime(2026, 12, 17, 12, 0)
    _seed(settings, now)
    timeline = timeline_service.build_timeline(settings, 12, now_dt=now)
    graph_store.rebuild_graph(settings)
    conn = graph_store.connect(settings.graph_db)
    try:
        graph = graph_store.get_graph(conn)
    finally:
        conn.close()
    node_ids = {node["id"] for node in graph["nodes"]}
    assert timeline["entries"]
    for entry in timeline["entries"]:
        assert entry["id"] in node_ids
        assert entry["title"]
        assert entry["path"].startswith(("01_Symptoms/", "02_Medications/"))
        assert isinstance(entry["snippet"], str) and len(entry["snippet"]) <= 240
    for point in timeline["severity_points"]:
        assert 1 <= point["severity"] <= 10


def test_timeline_api_validation_and_loading(api_client, settings):
    _seed_api_vault(settings)

    default = api_client.get("/api/timeline")
    assert default.status_code == 200
    data = default.json()
    assert data["months"] == 6
    assert data["symptom_count"] == 2  # recent + mid (120 days)
    assert data["medication_change_count"] == 1
    assert data["entries"]
    assert data["severity_points"]
    assert data["medication_markers"]

    three = api_client.get("/api/timeline", params={"months": 3})
    assert three.status_code == 200
    three_data = three.json()
    assert three_data["months"] == 3
    assert three_data["symptom_count"] == 1
    assert {e["id"] for e in three_data["entries"]} == {"sym_recent", "med_001"}

    twelve = api_client.get("/api/timeline", params={"months": 12})
    assert twelve.status_code == 200
    twelve_data = twelve.json()
    assert twelve_data["symptom_count"] == 3
    assert {e["id"] for e in twelve_data["entries"]} == {
        "sym_recent",
        "sym_mid",
        "sym_old",
        "med_001",
    }

    bad = api_client.get("/api/timeline", params={"months": 4})
    assert bad.status_code == 400
    assert "3, 6 or 12" in bad.json()["detail"]
    assert api_client.get("/api/timeline", params={"months": "abc"}).status_code == 422


def test_timeline_respects_token_and_session_auth(monkeypatch, settings):
    _seed_api_vault(settings)
    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        assert client.get("/api/timeline").status_code == 401
        ok = client.get(
            "/api/timeline",
            headers={"X-HealthVault-Token": TOKEN},
        )
        assert ok.status_code == 200 and ok.json()["months"] == 6

        sign = client.post("/api/auth/session", json={"token": TOKEN})
        assert sign.status_code == 200
        assert client.get("/api/timeline", params={"months": 3}).status_code == 200
