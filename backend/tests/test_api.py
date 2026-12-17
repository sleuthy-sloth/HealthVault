"""API integration tests with a temporary vault and no Ollama server."""
from __future__ import annotations

import datetime as dt

from app.services import vault as v


def test_health_endpoint(api_client):
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["local_only"] is True
    assert data["disclaimer"]
    assert "not a medical diagnosis" in data["disclaimer"]
    assert data["vault"]["exists"] is True
    assert data["watcher"]["enabled"] is False
    assert data["graph"]["available"] is True


def test_ingest_text_graph_and_node_roundtrip(api_client, settings):
    resp = api_client.post(
        "/api/ingest/text",
        json={"text": "I feel dizzy when I stand up and my left hand is tingling."},
    )
    assert resp.status_code == 200
    ingest = resp.json()
    assert ingest["path"].startswith("01_Symptoms/")
    assert (settings.vault / ingest["path"]).is_file()

    assert api_client.get("/api/graph").json()["nodes"] == []

    rebuild = api_client.post("/api/graph/rebuild", json={})
    assert rebuild.status_code == 200
    assert rebuild.json()["nodes"] == 1

    graph = api_client.get("/api/graph").json()
    assert len(graph["nodes"]) == 1
    node_id = graph["nodes"][0]["id"]

    node = api_client.get(f"/api/graph/node/{node_id}")
    assert node.status_code == 200
    body = node.json()
    assert body["type"] == "symptom"
    assert body["id"] == node_id
    assert api_client.get("/api/graph/node/does-not-exist").status_code == 404


def test_research_provider_and_report_flow(api_client, settings, sample_provider):
    created = api_client.post(
        "/api/ingest/research",
        json={"urls": ["https://example.org/a"], "source": "test"},
    )
    assert created.status_code == 200
    assert len(created.json()["created"]) == 1

    provs = api_client.get("/api/providers").json()["providers"]
    assert len(provs) == 1 and provs[0]["id"] == "prov_001"

    generated = api_client.post("/api/reports/generate/prov_001")
    assert generated.status_code == 200
    report = generated.json()
    assert "not a medical diagnosis" in report["disclaimer"]
    assert report["markdown_path"].startswith("06_Reports/")

    content = api_client.get(
        "/api/reports/content", params={"path": report["markdown_path"]}
    )
    assert content.status_code == 200
    assert "not a medical diagnosis" in content.json()["markdown"].lower()

    reports = api_client.get("/api/reports").json()["reports"]
    assert len(reports) == 1
    assert reports[0]["provider_id"] == "prov_001"

    # Path traversal outside 06_Reports/ is rejected
    bad = api_client.get("/api/reports/content", params={"path": "../SPEC.md"})
    assert bad.status_code == 400
    assert api_client.get("/api/reports/pdf", params={"path": "../SPEC.md"}).status_code == 400

    assert api_client.post("/api/reports/generate/unknown").status_code == 404


def test_provider_route_with_llm_unavailable_does_not_error(api_client, sample_provider):
    resp = api_client.post("/api/reports/generate/prov_001")
    assert resp.status_code == 200
    assert resp.json()["symptom_count"] == 0


def test_media_endpoint_serves_only_vault_media(api_client, settings):
    media = settings.vault / "03_Media" / "2026-12" / "x.png"
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"\x89PNG\r\n\x1a\n fake")

    ok = api_client.get("/api/media", params={"path": "03_Media/2026-12/x.png"})
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "image/png"

    outside = api_client.get("/api/media", params={"path": "../SPEC.md"})
    assert outside.status_code == 400
    missing = api_client.get("/api/media", params={"path": "03_Media/2026-12/nope.png"})
    assert missing.status_code == 404


def test_calendar_import_endpoint(api_client, settings):
    today = dt.datetime.now().replace(microsecond=0)
    future = today + dt.timedelta(days=14)
    v.write_note(
        settings.vault / "05_Providers" / "dr-jane-smith.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2020, 1, 1),
            "next_visit": None,
            "focus_areas": [],
        },
        "Notes",
    )
    ics = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\n"
        "SUMMARY:Neurology follow-up with Dr. Jane Smith\r\n"
        f"DTSTART:{future:%Y%m%dT%H%M%S}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    resp = api_client.post("/api/calendar/import", json={"ics": ics})
    assert resp.status_code == 200
    assert resp.json()["providers_updated"] == 1
    meta, _ = v.read_note(settings.vault / "05_Providers" / "dr-jane-smith.md")
    assert str(meta["next_visit"])[:10] == future.date().isoformat()
