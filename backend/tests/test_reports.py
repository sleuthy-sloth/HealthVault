"""Provider Update Reports: content, disclaimer, offline Markdown (+ optional PDF)."""
from __future__ import annotations

import datetime as dt

import pytest

from app.services import report_generator as rg
from app.services import vault as v


def seed(settings):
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
        "Provider notes",
    )

    v.write_note(
        settings.vault / "01_Symptoms" / "before.md",
        {
            "id": "sym_old",
            "type": "symptom",
            "date": dt.datetime(2026, 8, 1, 9, 0),
            "severity": 3,
            "raw_description": "Old symptom before the last visit",
            "clinical_terms": [{"term": "Headache", "code_hint": "ICD-10: R51"}],
            "body_systems": ["neurological"],
            "related_media": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )

    media = settings.vault / "03_Media" / "2026-12" / "flush_01.jpg"
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"\xff\xd8\xff fake jpeg")

    v.write_note(
        settings.vault / "01_Symptoms" / "after.md",
        {
            "id": "sym_new",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 17, 14, 30),
            "severity": 6,
            "body_systems": ["neurological", "dermatological"],
            "raw_description": "Tingling in left fingers and flushed cheeks",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "related_media": ["[[03_Media/2026-12/flush_01.jpg]]"],
            "related_research": ["[[histamine-study]]"],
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
            "frequency": "Daily AM",
            "status": "active",
            "started": dt.date(2026, 6, 1),
            "changelog": [
                {
                    "date": dt.datetime(2026, 12, 16, 9, 0),
                    "change": "Increased from 10mg to 25mg",
                    "reason": "Partial symptom relief",
                }
            ],
        },
        "Med body",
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
            "summary": "Histamine can cause flushing.",
        },
        "Research body",
    )


def test_generate_report_is_non_diagnostic_and_offline_ready(settings):
    seed(settings)
    result = rg.generate_report(settings, "prov_001", llm=None)

    assert result["title"] == rg.TITLE
    assert "not a medical diagnosis" in result["disclaimer"]
    assert result["provider"]["name"] == "Dr. Jane Smith"
    assert result["symptom_count"] == 1

    md_path = settings.vault / result["markdown_path"]
    assert md_path.is_file() and md_path.parent.name == "06_Reports"
    assert md_path.suffix == ".md"

    meta, body = v.read_note(md_path)
    assert meta["type"] == "report"
    assert meta["provider"] == "Dr. Jane Smith"
    assert meta["provider_id"] == "prov_001"
    assert meta["symptom_count"] == 1
    assert "not a medical diagnosis" in meta["disclaimer"]

    assert "Patient-Reported Symptom Summary & Clinical Terminology Reference" in body
    assert "not a medical diagnosis" in body
    assert "Tingling in left fingers and flushed cheeks" in body
    assert "Old symptom before the last visit" not in body
    assert "Paresthesia" in body
    assert "Increased from 10mg to 25mg" in body
    assert "Histamine and flushing study" in body
    assert "03_Media/2026-12/flush_01.jpg" in body
    assert "Questions to consider asking" in body
    assert "Advocacy & charting script" in body

    if result["pdf_path"]:
        pdf = settings.vault / result["pdf_path"]
        assert pdf.is_file() and pdf.suffix == ".pdf"
    else:
        assert result["warning"]


def test_report_with_no_new_symptoms_still_valid(settings):
    seed(settings)
    v.write_note(
        settings.vault / "01_Symptoms" / "after.md",
        {
            "id": "sym_new",
            "type": "symptom",
            "date": dt.datetime(2026, 8, 15, 9, 0),
            "raw_description": "Not since last visit",
            "clinical_terms": [],
            "related_media": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )
    result = rg.generate_report(settings, "prov_001", llm=None)
    meta, body = v.read_note(settings.vault / result["markdown_path"])
    assert result["symptom_count"] == 0
    assert "No new symptom notes were logged" in body
    assert "not a medical diagnosis" in body


def test_list_providers_and_reports(settings):
    seed(settings)
    providers = rg.list_providers(settings.vault)
    assert len(providers) == 1
    p = providers[0]
    assert p["id"] == "prov_001" and p["name"] == "Dr. Jane Smith"
    assert p["last_visit"] == "2026-09-14"
    assert p["next_visit"] == "2026-12-22"
    assert p["has_report"] is False

    rg.generate_report(settings, "prov_001")
    providers = rg.list_providers(settings.vault)
    assert providers[0]["has_report"] is True

    reports = rg.list_reports(settings.vault)
    assert len(reports) == 1
    assert reports[0]["provider_id"] == "prov_001"
    assert reports[0]["symptom_count"] == 1
    assert "not a medical diagnosis" in reports[0]["disclaimer"]


def test_missing_provider_raises_lookup_error(settings):
    with pytest.raises(LookupError):
        rg.generate_report(settings, "does-not-exist")
