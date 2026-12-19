"""GET /api/search — local vault text search with highlighted snippets."""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from app.services import graph_store
from app.services import search as search_service
from app.services import vault as v

TOKEN = "search-token-0123456789abcdef"


def _seed_vault(settings):
    v.write_note(
        settings.vault / "01_Symptoms" / "tingling.md",
        {
            "id": "sym_001",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 17, 14, 30),
            "severity": 6,
            "raw_description": "Tingling in left fingers and flushed cheeks",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "body_systems": ["neurological"],
            "related_media": [],
            "related_meds": [],
            "related_research": [],
            "status": "processed",
        },
        "Body about tingling after lunch.",
    )
    v.write_note(
        settings.vault / "02_Medications" / "histamine-blocker.md",
        {
            "id": "med_001",
            "type": "medication",
            "name": "Histamine Blocker",
            "dosage": "25mg",
            "frequency": "Daily AM",
            "status": "active",
            "started": dt.date(2026, 6, 1),
            "changelog": [
                {
                    "date": dt.datetime(2026, 12, 16, 9, 0),
                    "change": "Increased to 25mg",
                    "reason": "Flushing relief",
                }
            ],
        },
        "Medication body.",
    )
    v.write_note(
        settings.vault / "05_Providers" / "dr-jane.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2026, 9, 14),
            "next_visit": dt.date(2026, 12, 22),
            "focus_areas": ["neurological"],
        },
        "Provider body.",
    )
    v.write_note(
        settings.vault / "04_Research" / "histamine-study.md",
        {
            "id": "res_001",
            "type": "research",
            "url": "https://example.org/study",
            "title": "Histamine and flushing study",
            "date": dt.date(2026, 12, 10),
            "status": "captured",
            "summary": "Histamine can cause flushing and tingling.",
        },
        "Research body about tingling pathways.",
    )


def test_search_finds_types_with_highlighted_snippets(settings):
    _seed_vault(settings)
    result = search_service.search_vault(settings, "tingling")
    assert result["query"] == "tingling"
    assert result["terms"] == ["tingling"]
    assert result["total"] == 2
    assert result["truncated"] is False
    assert result["counts"] == {
        "symptom": 1,
        "medication": 0,
        "provider": 0,
        "research": 1,
    }
    assert {r["type"] for r in result["results"]} == {"symptom", "research"}
    for item in result["results"]:
        assert item["id"] in {"sym_001", "res_001"}
        assert item["path"].startswith(("01_Symptoms/", "04_Research/"))
        assert item["title"]
        assert "score" not in item
        assert item["highlights"]
        for span in item["highlights"]:
            assert item["snippet"][span["start"] : span["end"]].lower() == "tingling"


def test_search_matches_each_type_and_requires_all_terms(settings):
    _seed_vault(settings)

    med = search_service.search_vault(settings, "Flushing")
    assert {r["type"] for r in med["results"]} == {"medication", "research"}
    assert med["counts"]["medication"] == 1
    assert all(r["highlights"] for r in med["results"])

    provider = search_service.search_vault(settings, "neurology")
    assert provider["total"] == 1
    assert provider["results"][0]["id"] == "prov_001"
    assert provider["results"][0]["type"] == "provider"
    assert provider["results"][0]["snippet"][
        provider["results"][0]["highlights"][0]["start"] :
        provider["results"][0]["highlights"][0]["end"]
    ].lower() == "neurology"

    dosage = search_service.search_vault(settings, "25mg")
    assert dosage["total"] == 1
    assert dosage["results"][0]["id"] == "med_001"

    # AND semantics across terms: only the research note has both.
    both = search_service.search_vault(settings, "tingling flushing")
    assert both["total"] == 1
    assert both["results"][0]["id"] == "res_001"

    none = search_service.search_vault(settings, "tingling 25mg")
    assert none["total"] == 0
    assert none["results"] == []
    assert all(n == 0 for n in none["counts"].values())


def test_search_api_validation_and_auth(api_client, settings):
    _seed_vault(settings)

    resp = api_client.get("/api/search", params={"q": "tingling"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert data["query"] == "tingling"
    assert all("snippet" in r and "highlights" in r for r in data["results"])

    missing = api_client.get("/api/search")
    assert missing.status_code == 422
    blank = api_client.get("/api/search", params={"q": "   "})
    assert blank.status_code == 400
    too_long = api_client.get("/api/search", params={"q": "x" * 201})
    assert too_long.status_code == 422


def test_search_respects_token_and_session_auth(monkeypatch, settings):
    _seed_vault(settings)
    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        assert client.get("/api/search", params={"q": "tingling"}).status_code == 401
        wrong = client.get(
            "/api/search",
            params={"q": "tingling"},
            headers={"X-HealthVault-Token": "wrong"},
        )
        assert wrong.status_code == 401

        ok = client.get(
            "/api/search",
            params={"q": "tingling"},
            headers={"X-HealthVault-Token": TOKEN},
        )
        assert ok.status_code == 200 and ok.json()["total"] == 2

        # Session cookie sign-in works for search too.
        sign = client.post("/api/auth/session", json={"token": TOKEN})
        assert sign.status_code == 200
        assert client.get("/api/search", params={"q": "tingling"}).status_code == 200


def test_search_result_ids_open_the_matching_graph_node(settings):
    _seed_vault(settings)
    graph_store.rebuild_graph(settings)

    result = search_service.search_vault(settings, "tingling")
    assert result["results"], "expected matching notes"

    conn = graph_store.connect(settings.graph_db)
    try:
        graph = graph_store.get_graph(conn)
    finally:
        conn.close()
    node_ids = {node["id"] for node in graph["nodes"]}
    assert all(item["id"] in node_ids for item in result["results"])
