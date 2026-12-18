"""Vault I/O and clinical terminology fallback."""
from __future__ import annotations

import datetime as dt

from app.services import terminology
from app.services import vault as v


def test_slugify_and_ids():
    assert v.slugify("Tingling in LEFT fingers!!") == "tingling-in-left-fingers"
    assert v.slugify("") == "note"
    a, b = v.new_id("sym"), v.new_id("sym")
    assert a.startswith("sym_") and b.startswith("sym_") and a != b


def test_note_roundtrip(settings):
    path = settings.vault / "01_Symptoms" / "roundtrip.md"
    when = dt.datetime(2026, 12, 17, 14, 30)
    v.write_note(path, {"id": "x1", "type": "symptom", "date": when, "severity": 5}, "## Body\nhello")
    meta, body = v.read_note(path)
    assert meta["id"] == "x1" and meta["severity"] == 5
    assert v.parse_datetime(meta["date"]) == when
    assert "hello" in body

    v.update_note(path, {"severity": 7})
    meta, _ = v.read_note(path)
    assert meta["severity"] == 7


def test_terminology_fallback_without_llm():
    result = terminology.extract_clinical_terms(
        "Tingling in left fingers and flushed cheeks after lunch", llm=None
    )
    terms = [t["term"] for t in result["clinical_terms"]]
    assert any("Paresthesia" in t for t in terms)
    assert any("Flushing" in t for t in terms)
    assert result["severity"] is None
    assert "neurological" in result["body_systems"]
    assert "not a medical diagnosis" in result["disclaimer"]
    assert result["summary"]


def test_terminology_uses_llm_when_available():
    class FakeLLM:
        def available(self):
            return True

        def chat_json(self, prompt, system=""):
            assert "raw_text" not in prompt or "Tingling" in prompt
            return {
                "summary": "Tingling fingers and flushed cheeks",
                "severity": 6,
                "body_systems": ["neurological", "dermatological"],
                "clinical_terms": [
                    {"term": "Paresthesia of upper extremity", "code_hint": "ICD-10: R20.2"}
                ],
            }

    # Severity is patient-entered only: the LLM's 6 is ignored because the
    # patient did not state a severity. The proposed term is an accepted
    # alias and is canonicalized to the allowlist term + hint.
    result = terminology.extract_clinical_terms("Tingling in left fingers", llm=FakeLLM())
    assert result["severity"] is None
    assert result["clinical_terms"][0]["term"] == "Paresthesia of skin"
    assert result["clinical_terms"][0]["code_hint"] == "ICD-10: R20.2"
    assert result["body_systems"] == ["neurological", "dermatological"]
    assert result["source"] == "llm"
    assert "not a medical diagnosis" in result["disclaimer"]


def test_terminology_llm_failure_falls_back():
    class BrokenLLM:
        def available(self):
            return True

        def chat_json(self, prompt, system=""):
            raise RuntimeError("boom")

    result = terminology.extract_clinical_terms("I feel dizzy when I stand up", llm=BrokenLLM())
    terms = [t["term"] for t in result["clinical_terms"]]
    assert any("Dizziness" in t for t in terms)
    assert "not a medical diagnosis" in result["disclaimer"]


def test_write_symptom_schema(settings):
    when = dt.datetime(2026, 12, 17, 14, 30)
    clinical = terminology.extract_clinical_terms("tingling in left fingers", llm=None)
    path, meta = v.write_symptom(
        settings.vault, "tingling in left fingers", clinical, when=when, source="test"
    )
    assert path.parent == settings.vault / "01_Symptoms"
    loaded, _ = v.read_note(path)
    assert loaded["type"] == "symptom"
    assert loaded["status"] == "processed"
    assert loaded.get("severity") is None
    assert loaded["clinical_terms"]
    assert loaded["date"] == when
    assert loaded["source"] == "test"
    assert meta["id"].startswith("sym_")


def test_input_parsing():
    assert v.parse_datetime("2026-09-14") == dt.datetime(2026, 9, 14)
    assert v.parse_datetime("2026-12-17T14:30:00Z") is not None
    assert v.parse_datetime("not a date") is None
    assert v.parse_datetime(None) is None
