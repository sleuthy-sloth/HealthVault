"""M6 zero-cloud guard: every inference/report-generation request must target a local host."""
from __future__ import annotations

import datetime as dt

import httpx

from app.config import Settings, assert_local_url
from app.services import report_generator as rg
from app.services import vault as v
from app.services.llm import OllamaClient


def _seed(settings):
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
        "Notes",
    )
    v.write_note(
        settings.vault / "01_Symptoms" / "tingling.md",
        {
            "id": "sym_001",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 17, 14, 30),
            "severity": 6,
            "body_systems": ["neurological"],
            "raw_description": "Tingling in left fingers",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "related_meds": [],
            "related_media": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )


def test_inference_and_report_generation_are_zero_cloud(settings):
    _seed(settings)

    seen_hosts: list[str] = []
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host or "")
        seen_paths.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:14b"}]})
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={
                    "message": {
                        "content": (
                            '{"overview": "One tingling note since last visit.",'
                            ' "questions": ["Could this be related to my medication?"],'
                            ' "patterns": ["Tingling reported once."]}'
                        )
                    }
                },
            )
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})
        return httpx.Response(404)

    client = OllamaClient(
        settings,
        client=httpx.Client(
            base_url=settings.ollama_base_url,
            transport=httpx.MockTransport(handler),
        ),
    )
    try:
        result = rg.generate_report(settings, "prov_001", llm=client)
    finally:
        client.close()

    assert seen_hosts, "expected local inference calls during report generation"
    assert set(seen_hosts) == {"127.0.0.1"}, seen_hosts
    assert "/api/tags" in seen_paths and "/api/chat" in seen_paths

    md = (settings.vault / result["markdown_path"]).read_text(encoding="utf-8")
    assert "One tingling note since last visit." in md
    assert "Could this be related to my medication?" in md
    assert "not a medical diagnosis" in md


def test_no_non_local_transport_is_allowed():
    # The guard itself refuses any external inference endpoint before a request is sent.
    for url in ("https://api.openai.com/v1", "https://generativelanguage.googleapis.com"):
        try:
            assert_local_url(url)
        except Exception as exc:  # CloudEgressError
            assert "Non-local" in str(exc)
        else:
            raise AssertionError(f"expected {url} to be blocked")


def test_local_settings_default(monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("VAULT_PATH", raising=False)
    s = Settings(_env_file=None)
    assert s.ollama_base_url.startswith("http://127.0.0.1")
    assert s.vault_path.name == "HealthVault"
