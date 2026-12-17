"""Notion -> HealthVault medication migration tests."""
from __future__ import annotations

import zipfile

import yaml

ROWS = [
    {
        "Name": "Med A",
        "Dosage": "10mg",
        "Frequency": "Daily AM",
        "Status": "Active",
        "Date": "2026-09-01",
        "Change": "Started",
        "Reason": "Baseline",
    },
    {
        "Name": "Med A",
        "Dosage": "25mg",
        "Frequency": "Daily AM",
        "Status": "Active",
        "Date": "2026-10-05",
        "Change": "Increased from 10mg to 25mg",
        "Reason": "Partial symptom relief",
    },
    {
        "Name": "Med B",
        "Dosage": "5mg",
        "Status": "Discontinued",
        "Date": "01/15/2026",
        "Change": "Stopped due to side effects",
    },
]

DATE_HEADER = "Date"


def test_rows_to_medications_groups_and_uses_latest(notion_migrate):
    meds = notion_migrate.rows_to_medications(ROWS)
    assert [m["name"] for m in meds] == ["Med A", "Med B"]

    a, b = meds
    assert a["dosage"] == "25mg"
    assert a["frequency"] == "Daily AM"
    assert a["status"] == "active"
    assert a["started"] == "2026-09-01"
    assert [c["change"] for c in a["changelog"]] == [
        "Started",
        "Increased from 10mg to 25mg",
    ]
    assert a["changelog"][1]["reason"] == "Partial symptom relief"

    assert b["status"] == "discontinued"
    assert b["started"] == "2026-01-15"
    assert b["changelog"][0]["change"] == "Stopped due to side effects"


def test_status_mapping(notion_migrate):
    assert notion_migrate.map_status("Stopped") == "discontinued"
    assert notion_migrate.map_status("On Hold") == "paused"
    assert notion_migrate.map_status("Active") == "active"
    assert notion_migrate.map_status("") == "active"


def test_render_note_has_valid_frontmatter_and_disclaimer(notion_migrate):
    med = notion_migrate.rows_to_medications(ROWS)[0]
    note = notion_migrate.render_medication_note(med)
    assert note.startswith("---\n")
    front = note.split("---", 2)[1]
    meta = yaml.safe_load(front)
    assert meta["type"] == "medication"
    assert meta["name"] == "Med A"
    assert meta["dosage"] == "25mg"
    assert meta["status"] == "active"
    assert meta["changelog"]
    assert "not a medical diagnosis" in note


def test_migrate_zip_writes_notes_and_is_idempotent(tmp_path, notion_migrate):
    export = tmp_path / "notion-export.zip"
    vault = tmp_path / "HealthVault"

    csv_text = (
        "Name,Dosage,Frequency,Status,Date,Change,Reason\n"
        "Med A,10mg,Daily AM,Active,2026-09-01,Started,Baseline\n"
        'Med A,25mg,Daily AM,Active,2026-10-05,Increased from 10mg to 25mg,"Partial symptom relief"\n'
    )
    md_text = "# Med A\n\n- note from the Notion page\n"

    with zipfile.ZipFile(export, "w") as zf:
        zf.writestr("Medication Database.csv", csv_text)
        zf.writestr("Med A.md", md_text)

    first = notion_migrate.migrate(export, vault)
    assert first["medications"] == 1
    assert len(first["created"]) == 1 and first["skipped"] == []

    out_file = vault / "02_Medications" / "med-a.md"
    assert out_file.is_file()
    text = out_file.read_text(encoding="utf-8")
    assert "note from the Notion page" in text
    assert "not a medical diagnosis" in text

    meta = yaml.safe_load(text.split("---", 2)[1])
    assert meta["type"] == "medication"
    assert meta["name"] == "Med A"
    assert meta["dosage"] == "25mg"
    assert len(meta["changelog"]) == 2

    second = notion_migrate.migrate(export, vault)
    assert second["created"] == [] and len(second["skipped"]) == 1

    overwritten = notion_migrate.migrate(export, vault, overwrite=True)
    assert len(overwritten["created"]) == 1


def test_migrate_dry_run_writes_nothing(tmp_path, notion_migrate):
    folder = tmp_path / "notion-csv"
    folder.mkdir()
    (folder / "Meds.csv").write_text(
        "Name,Dosage,Date,Change\nMed A,10mg,2026-09-01,Started\n", encoding="utf-8"
    )
    vault = tmp_path / "HealthVault"
    result = notion_migrate.migrate(folder, vault, dry_run=True)
    assert result["medications"] == 1
    assert len(result["created"]) == 1
    assert not (vault / "02_Medications").exists() or not list((vault / "02_Medications").glob("*.md"))


def test_unrelated_csv_is_ignored(tmp_path, notion_migrate):
    folder = tmp_path / "export"
    folder.mkdir()
    (folder / "Groceries.csv").write_text("Item,Qty\nApples,3\n", encoding="utf-8")
    result = notion_migrate.migrate(folder, tmp_path / "Vault")
    assert result["medications"] == 0
