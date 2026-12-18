"""Regression tests for the critical review findings (C1-C4).

C1 git bleed / C2 auth / C3 local-only honesty / C4 clinical guardrails.
"""
from __future__ import annotations

import datetime as dt
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services import report_generator as rg
from app.services import terminology
from app.services import vault as v

REPO_ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-token-0123456789abcdef"


def _client(monkeypatch, settings, *, token: str | None, host: str) -> TestClient:
    if token is None:
        monkeypatch.delenv("HEALTHVAULT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("HEALTHVAULT_TOKEN", token)
    from app.main import create_app

    return TestClient(create_app(), client=(host, 50000))


# --- C1: vault content is git-ignored ---------------------------------------

@pytest.mark.parametrize(
    "path",
    [
        "HealthVault/01_Symptoms/2026-12-17-headache.md",
        "HealthVault/02_Medications/testmed.md",
        "HealthVault/03_Media/2026-12/flush.jpg",
        "HealthVault/03_Media/2026-12/voice.m4a",
        "HealthVault/05_Providers/dr-smith.md",
        "HealthVault/04_Research/study.md",
        "HealthVault/06_Reports/2026-12-17-dr-update.md",
        "HealthVault/06_Reports/2026-12-17-dr-update.pdf",
        "HealthVault/_system/calendar.ics",
        "HealthVault/00_Inbox/voice.m4a",
        "calendar.ics",
    ],
)
def test_phi_paths_are_git_ignored(path):
    if shutil.which("git") is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("git checkout not available")
    result = subprocess.run(
        ["git", "check-ignore", "-q", path], cwd=REPO_ROOT, capture_output=True
    )
    assert result.returncode == 0, f"{path} must be git-ignored"


@pytest.mark.parametrize(
    "path",
    [
        "HealthVault/01_Symptoms/.gitkeep",
        "HealthVault/_system/clinical_terms.md",
        "HealthVault/_system/templates/symptom.md",
        ".env.example",
    ],
)
def test_skeleton_paths_stay_trackable(path):
    if shutil.which("git") is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("git checkout not available")
    result = subprocess.run(
        ["git", "check-ignore", "-q", path], cwd=REPO_ROOT, capture_output=True
    )
    assert result.returncode == 1, f"{path} should remain trackable"


# --- C2: auth ----------------------------------------------------------------

def test_no_token_loopback_allowed_non_loopback_rejected(monkeypatch, settings):
    with _client(monkeypatch, settings, token=None, host="127.0.0.1") as client:
        assert client.get("/api/health").status_code == 200
    with _client(monkeypatch, settings, token=None, host="100.64.0.10") as client:
        resp = client.get("/api/health")
        assert resp.status_code == 403
        assert client.post("/api/ingest/text", json={"text": "dizzy"}).status_code == 403
        assert client.get("/api/graph").status_code == 403


def test_token_required_when_configured(monkeypatch, settings):
    with _client(monkeypatch, settings, token=TOKEN, host="100.64.0.10") as client:
        assert client.get("/api/health").status_code == 401
        assert (
            client.get("/api/health", headers={"X-HealthVault-Token": "wrong"}).status_code
            == 401
        )
        assert (
            client.get("/api/health", headers={"X-HealthVault-Token": TOKEN}).status_code
            == 200
        )
        assert (
            client.get("/api/health", headers={"Authorization": f"Bearer {TOKEN}"}).status_code
            == 200
        )
        # Docs are disabled entirely when a token is configured: auth
        # rejects first, and even with the token there is no docs route.
        assert client.get("/docs").status_code == 401
        assert client.get("/docs", headers={"X-HealthVault-Token": TOKEN}).status_code == 404
        assert client.get("/openapi.json", headers={"X-HealthVault-Token": TOKEN}).status_code == 404
    # Even loopback must present the token once one is configured.
    with _client(monkeypatch, settings, token=TOKEN, host="127.0.0.1") as client:
        assert client.get("/api/health").status_code == 401


def test_cors_regex_is_cgnat_only(monkeypatch, settings):
    with _client(monkeypatch, settings, token=None, host="127.0.0.1") as client:
        ok = client.options(
            "/api/health",
            headers={
                "Origin": "http://100.64.0.10:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert ok.headers.get("access-control-allow-origin") == "http://100.64.0.10:3000"
        # 100.200.x.x is public space, not Tailscale CGNAT.
        bad = client.options(
            "/api/health",
            headers={
                "Origin": "http://100.200.0.10:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert bad.headers.get("access-control-allow-origin") is None
        assert bad.headers.get("access-control-allow-credentials") is None


# --- C3: local-only honesty ---------------------------------------------------

def test_health_local_only_computed_and_no_vault_path(monkeypatch, settings):
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://api.example.com")
    with _client(monkeypatch, settings, token=None, host="127.0.0.1") as client:
        data = client.get("/api/health").json()
    assert data["local_only"] is False
    assert data["ollama"]["local_host"] is False
    assert "path" not in data["vault"]
    assert data["auth"]["mode"] == "loopback-only"


def test_daemon_refuses_remote_hub(browser_sync):
    assert browser_sync.is_local_hub_url("http://127.0.0.1:8000")
    assert browser_sync.is_local_hub_url("http://100.64.0.10:8000")
    assert browser_sync.is_local_hub_url("https://hub.tailnet.ts.net")
    assert browser_sync.is_local_hub_url("http://192.168.1.20:8000")
    assert not browser_sync.is_local_hub_url("https://example.com")
    assert not browser_sync.is_local_hub_url("http://100.200.0.10:8000")
    assert not browser_sync.is_local_hub_url("http://hub.example.org:8000")
    with pytest.raises(ValueError):
        browser_sync.assert_local_hub_url("https://example.com")
    browser_sync.assert_local_hub_url("https://example.com", allow_remote=True)


def test_daemon_chrome_flag_finds_chromium_history(tmp_path, browser_sync):
    import sqlite3
    import time

    profile = tmp_path / "chrome-profile"
    profile.mkdir()
    conn = sqlite3.connect(str(profile / "History"))
    conn.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "last_visit_time INTEGER, hidden INTEGER DEFAULT 0)"
    )
    conn.commit()
    conn.close()
    # A Firefox db also exists; --browser chrome must still pick History.
    (profile / "places.sqlite").write_bytes(b"not a db")
    found, kind = browser_sync.find_history_db(profile, "chrome")
    assert found.name == "History" and kind == "chromium"
    assert time.time() > 0  # keep import used


# --- C4: terminology guardrails ----------------------------------------------

class _FakeLLM:
    def __init__(self, payload):
        self.payload = payload

    def available(self):
        return True

    def chat_json(self, prompt, system=""):
        return self.payload


def test_llm_diagnosis_term_is_dropped_and_flagged():
    llm = _FakeLLM(
        {
            "summary": "Tingling",
            "severity": 9,
            "body_systems": ["neurological"],
            "clinical_terms": [
                {"term": "Multiple sclerosis", "code_hint": "ICD-10: G35"},
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: FAKE"},
            ],
        }
    )
    result = terminology.extract_clinical_terms("tingling in my hand", llm=llm)
    terms = [t["term"] for t in result["clinical_terms"]]
    assert terms == ["Paresthesia of skin"]
    # Code hint comes from the allowlist, not the model.
    assert result["clinical_terms"][0]["code_hint"] == "ICD-10: R20.2"
    assert result["dropped_terms"] == ["Multiple sclerosis"]
    assert result["severity"] is None  # LLM severity ignored


def test_negation_and_word_boundaries():
    result = terminology.extract_clinical_terms(
        "No headache today, feeling hot", llm=None
    )
    terms = [t["term"] for t in result["clinical_terms"]]
    assert "Headache" not in terms
    assert any("Fever" in t for t in terms)

    result = terminology.extract_clinical_terms(
        "Took a photo at the hotel, no fever", llm=None
    )
    terms = [t["term"] for t in result["clinical_terms"]]
    assert not any("Fever" in t for t in terms)

    result = terminology.extract_clinical_terms("headache-free and not dizzy", llm=None)
    terms = [t["term"] for t in result["clinical_terms"]]
    assert "Headache" not in terms
    assert not any("Dizziness" in t for t in terms)


def test_patient_reported_severity_only_and_clamped():
    assert terminology.patient_reported_severity("pain is 6/10 today") == 6
    assert terminology.patient_reported_severity("severity: 99") == 10
    assert terminology.patient_reported_severity("rated it 0 out of 10") == 1
    assert terminology.patient_reported_severity("really bad headache") is None
    assert terminology.clamp_severity(99) == 10
    assert terminology.clamp_severity(True) is None
    assert terminology.clamp_severity("6") is None


# --- C4: report guardrails -----------------------------------------------------

def _seed_report(settings, *, focus=None, allergies=None):
    v.write_note(
        settings.vault / "05_Providers" / "dr-smith.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2026, 9, 14),
            "next_visit": dt.date(2026, 12, 22),
            "focus_areas": focus or [],
            "allergies": allergies or [],
        },
        "Notes",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "neuro.md",
        {
            "id": "sym_neuro",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 10, 9, 0),
            "severity": 99,  # manual entry out of range: must clamp
            "raw_description": "Tingling in left fingers",
            "clinical_terms": [{"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}],
            "body_systems": ["neurological"],
            "related_media": [],
            "related_research": [],
        },
        "Body",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "skin.md",
        {
            "id": "sym_skin",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 11, 9, 0),
            "severity": 4,
            "raw_description": "Flushed cheeks",
            "clinical_terms": [{"term": "Flushing", "code_hint": "ICD-10: R23.2"}],
            "body_systems": ["dermatological"],
            "related_media": [],
            "related_research": [],
        },
        "Body",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "future.md",
        {
            "id": "sym_future",
            "type": "symptom",
            "date": dt.datetime(2999, 1, 1, 9, 0),
            "severity": 5,
            "raw_description": "Future symptom that has not happened",
            "clinical_terms": [],
            "body_systems": ["neurological"],
            "related_media": [],
            "related_research": [],
        },
        "Body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "testmed.md",
        {
            "id": "med_001",
            "type": "medication",
            "name": "TestMed",
            "dosage": "25mg",
            "frequency": "Daily AM",
            "status": "active",
            "started": dt.date(2026, 6, 1),
            "changelog": [],
        },
        "Med",
    )
    v.write_note(
        settings.vault / "02_Medications" / "oldmed.md",
        {
            "id": "med_002",
            "type": "medication",
            "name": "OldMed",
            "dosage": "5mg",
            "frequency": "Nightly",
            "status": "discontinued",
            "started": dt.date(2025, 1, 1),
            "changelog": [],
        },
        "Med",
    )


def test_report_renders_current_meds_allergies_and_clamps(settings):
    _seed_report(settings, allergies=["penicillin"])
    result = rg.generate_report(settings, "prov_001", llm=None)
    _meta, body = v.read_note(settings.vault / result["markdown_path"])
    assert "## Current medications" in body
    assert "TestMed" in body and "25mg" in body and "Daily AM" in body
    assert "Discontinued (recorded): OldMed" in body
    assert "## Allergies" in body and "penicillin" in body
    assert "10/10" in body and "99/10" not in body  # severity clamped
    assert "Future symptom" not in body  # future-dated excluded


def test_report_focus_areas_filter_with_count(settings):
    _seed_report(settings, focus=["neurological"])
    result = rg.generate_report(settings, "prov_001", llm=None)
    _meta, body = v.read_note(settings.vault / result["markdown_path"])
    assert "Tingling in left fingers" in body
    assert "Flushed cheeks" not in body
    assert "1 of 2 symptom note(s)" in body
    assert "TestMed" in body  # meds always shown


def test_report_llm_narrative_diagnostic_phrasing_falls_back(settings):
    _seed_report(settings)
    llm = _FakeLLM(
        {
            "overview": "## Summary\nYou have multiple sclerosis. [link](https://example.com)",
            "questions": ["Should I start taking TestMed twice daily?"],
            "patterns": ["![x](https://tracker.example/pixel) Symptoms worsening"],
        }
    )
    result = rg.generate_report(settings, "prov_001", llm=llm)
    _meta, body = v.read_note(settings.vault / result["markdown_path"])
    assert "multiple sclerosis" not in body.lower()
    assert "tracker.example" not in body
    assert "patient-reported symptom note(s) were logged" in body  # deterministic fallback


def test_temporal_pattern_counts_after_only():
    data = {
        "symptoms": [
            {"date": "2026-12-15T09:00:00", "body_systems": []},  # before change
            {"date": "2026-12-17T09:00:00", "body_systems": []},  # after change
        ],
        "medication_changes": [{"date": "2026-12-16"}],
    }
    patterns = rg._fallback_patterns(data)
    assert any("1 of 2" in p and "after a medication change" in p for p in patterns)
