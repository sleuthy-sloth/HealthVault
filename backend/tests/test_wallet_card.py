"""GET /api/card — local emergency wallet card data from the vault."""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from app.services import vault as v
from app.services import wallet_card

TOKEN = "card-token-0123456789abcdef"


def _seed(settings) -> None:
    v.write_note(
        settings.vault / "05_Providers" / "dr-jane-smith.md",
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "phone": "+1 555 0100",
            "last_visit": dt.date(2026, 9, 14),
            "next_visit": dt.date(2026, 12, 22),
            "focus_areas": [],
            "allergies": ["penicillin"],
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
            "focus_areas": [],
            "allergies": ["Penicillin", "latex"],
        },
        "Notes",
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
            "allergies": ["sulfa"],
            "changelog": [],
        },
        "Med body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "old-med.md",
        {
            "id": "med_002",
            "type": "medication",
            "name": "OldMed",
            "dosage": "5mg",
            "frequency": "Daily",
            "status": "discontinued",
            "started": dt.date(2025, 1, 1),
            "changelog": [],
        },
        "Med body",
    )
    v.write_note(
        settings.vault / "02_Medications" / "paused-med.md",
        {
            "id": "med_003",
            "type": "medication",
            "name": "PausedMed",
            "dosage": "10mg",
            "frequency": "Daily",
            "status": "paused",
            "started": dt.date(2025, 1, 1),
            "changelog": [],
        },
        "Med body",
    )
    v.write_note(
        settings.vault / "_system" / "emergency_contacts.md",
        {
            "id": "emergency_contacts",
            "type": "emergency_contacts",
            "contacts": [
                {"name": "Alex Doe", "relation": "Partner", "phone": "+1 555 0199"},
                {"name": "Sam Doe", "relation": "Sibling", "phone": ""},
            ],
        },
        "Contacts body",
    )


def test_build_wallet_card_collects_fields_and_warns(settings):
    _seed(settings)
    card = wallet_card.build_wallet_card(settings, now_dt=dt.datetime(2026, 12, 17, 12, 0))

    assert card["generated_at"] == "2026-12-17T12:00:00"
    assert card["vault_name"] == settings.vault.name

    assert [m["name"] for m in card["medications"]] == ["TestMed"]
    med = card["medications"][0]
    assert med["dosage"] == "25mg" and med["frequency"] == "Daily AM"
    assert med["edit_path"] == "02_Medications/test-med.md"
    assert (settings.vault / med["edit_path"]).is_file()

    assert {a.lower() for a in card["allergies"]} == {"penicillin", "latex", "sulfa"}
    assert len(card["allergies"]) == 3  # deduplicated case-insensitively

    assert card["contacts_exists"] is True
    assert card["contacts_path"] == "_system/emergency_contacts.md"
    contacts = card["emergency_contacts"]
    assert [c["name"] for c in contacts] == ["Alex Doe", "Sam Doe"]
    assert contacts[0]["phone"] == "+1 555 0199" and contacts[1]["phone"] == ""
    assert contacts[0]["edit_path"] == "_system/emergency_contacts.md"

    providers = card["providers"]
    assert [p["name"] for p in providers] == ["Dr. Alex Smith", "Dr. Jane Smith"]
    phone_by_name = {p["name"]: p["phone"] for p in providers}
    assert phone_by_name["Dr. Jane Smith"] == "+1 555 0100"
    assert phone_by_name["Dr. Alex Smith"] == ""
    assert all((settings.vault / p["edit_path"]).is_file() for p in providers)

    warnings = card["warnings"]
    assert any("Provider phone missing: Dr. Alex Smith" in w for w in warnings)
    assert any("Emergency contact missing phone: Sam Doe" in w for w in warnings)
    assert not any("Medication missing" in w for w in warnings)
    assert not any("No active medications" in w for w in warnings)
    assert not any("No allergies recorded" in w for w in warnings)
    assert card["disclaimer"] == "Patient-reported — not a medical diagnosis."


def test_empty_vault_warns_for_every_missing_section(settings):
    card = wallet_card.build_wallet_card(settings)
    assert card["medications"] == []
    assert card["allergies"] == []
    assert card["emergency_contacts"] == []
    assert card["providers"] == []
    assert card["contacts_exists"] is False
    warnings = " ".join(card["warnings"])
    assert "emergency_contacts.md" in warnings
    assert "No active medications recorded." in warnings
    assert "No allergies recorded" in warnings
    assert "No provider notes found" in warnings


def test_missing_medication_fields_warn(settings):
    v.write_note(
        settings.vault / "02_Medications" / "incomplete.md",
        {
            "id": "med_x",
            "type": "medication",
            "name": "IncompleteMed",
            "status": "active",
            "started": dt.date(2026, 1, 1),
        },
        "Med body",
    )
    card = wallet_card.build_wallet_card(settings)
    assert card["medications"][0]["name"] == "IncompleteMed"
    assert card["medications"][0]["dosage"] == ""
    warnings = " ".join(card["warnings"])
    assert "Medication missing dosage: IncompleteMed." in warnings
    assert "Medication missing frequency: IncompleteMed." in warnings


def test_card_endpoint_and_auth(monkeypatch, settings, api_client):
    _seed(settings)
    resp = api_client.get("/api/card")
    assert resp.status_code == 200
    data = resp.json()
    assert data["medications"][0]["name"] == "TestMed"
    assert data["emergency_contacts"][0]["name"] == "Alex Doe"
    assert data["vault_name"] == settings.vault.name

    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        assert client.get("/api/card").status_code == 401
        ok = client.get("/api/card", headers={"X-HealthVault-Token": TOKEN})
        assert ok.status_code == 200 and ok.json()["vault_name"] == settings.vault.name
        sign = client.post("/api/auth/session", json={"token": TOKEN})
        assert sign.status_code == 200
        assert client.get("/api/card").status_code == 200
