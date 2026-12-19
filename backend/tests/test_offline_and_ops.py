"""Offline HTML reports, encrypted/scheduled backups, and smoke-test helpers."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative_path: str):
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {relative_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Feature 1: self-contained offline HTML reports --------------------------
def test_report_generation_writes_self_contained_offline_html(api_client, settings, sample_provider):
    ingest = api_client.post(
        "/api/ingest/text",
        json={"text": "Tingling in left fingers and flushed cheeks after lunch."},
    )
    assert ingest.status_code == 200

    resp = api_client.post("/api/reports/generate/prov_001")
    assert resp.status_code == 200
    data = resp.json()

    assert data["html_path"] and data["html_path"].endswith("-update.html")
    html_file = settings.vault / data["html_path"]
    assert html_file.is_file()
    html = html_file.read_text(encoding="utf-8")

    assert html.startswith("<!doctype html>")
    assert "Content-Security-Policy" in html
    assert "default-src 'none'" in html and "style-src 'unsafe-inline'" in html
    # No scripts, no external stylesheets/images: opening it cannot fetch anything.
    assert "<script" not in html.lower()
    assert "<link" not in html.lower()
    assert 'src="http' not in html and "src='http" not in html
    # Advocacy scripts live in a <details> drawer (no JavaScript required).
    assert "<details" in html
    assert "<summary>Advocacy &amp; Charting Scripts</summary>" in html
    assert "<h2>Questions to consider asking</h2>" in html
    assert "<h2>Advocacy &amp; charting script</h2>" in html
    # Scripts are not duplicated in the main body.
    assert html.count("Questions to consider asking") == 1
    assert html.count(">Advocacy &amp; charting script<") == 1
    # Content and disclaimer are present.
    assert "Patient-Reported Symptom Summary &amp; Clinical Terminology Reference" in html
    assert "not a medical diagnosis" in html
    assert "Tingling in left fingers" in html

    content = api_client.get(
        "/api/reports/content", params={"path": data["markdown_path"]}
    ).json()
    assert content["html_path"] == data["html_path"]
    assert content["markdown"]

    reports = api_client.get("/api/reports").json()["reports"]
    assert reports[0]["html_path"] == data["html_path"]

    served = api_client.get("/api/reports/html", params={"path": data["markdown_path"]})
    assert served.status_code == 200
    assert served.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in served.headers["content-security-policy"]

    # Path traversal outside 06_Reports/ is still rejected.
    assert api_client.get("/api/reports/html", params={"path": "../SPEC.md"}).status_code == 400
    assert (
        api_client.get("/api/reports/content", params={"path": data["html_path"]}).status_code
        == 400
    )


def test_build_offline_html_has_no_duplicate_scripts_and_strips_body():
    from app.services import report_generator as backup

    sample = (
        "# Title\n\n> **Disclaimer**\n\n## New symptoms\n\n- Row\n\n"
        "## Questions to consider asking\n\n1. A question?\n\n"
        "## Advocacy & charting script\n\n\"Read this aloud.\"\n"
    )
    main_md, scripts_md = backup._split_scripts_section(sample)
    assert "New symptoms" in main_md and "A question?" not in main_md
    assert "A question?" in scripts_md and "Read this aloud." in scripts_md
    assert "## Questions" not in main_md and "## Advocacy" not in main_md

    html = backup.build_offline_html(sample, "T")
    assert html.count("A question?") == 1
    assert html.count("Read this aloud.") == 1
    assert "<details" in html and "<script" not in html.lower()


# --- Feature 3: encrypted backups, verify, scheduling files ------------------
def _make_vault(root: Path) -> Path:
    vault = root / "MyVault"
    for name in (
        "00_Inbox",
        "01_Symptoms",
        "02_Medications",
        "03_Media",
        "04_Research",
        "05_Providers",
        "06_Reports",
    ):
        (vault / name).mkdir(parents=True)
    (vault / "01_Symptoms" / "keep.md").write_text("keep me", encoding="utf-8")
    (vault / "03_Media" / "photo.jpg").write_bytes(b"\xff\xd8\xff fake")
    return vault


def test_plain_backup_verify_and_restore(tmp_path):
    mod = _load("backup_vault", "scripts/backup_vault.py")
    vault = _make_vault(tmp_path)
    archive = mod.backup(vault, tmp_path / "backups", exclude_derived=True)
    assert archive.name.endswith(".tar.gz") and not mod.is_encrypted(archive)

    report = mod.verify(archive)
    assert report["ok"] is True and report["encrypted"] is False
    assert report["markdown_files"] == 1 and report["media_files"] == 1

    dest = mod.restore(archive, tmp_path / "restored")
    restored = list(dest.rglob("keep.md"))
    assert len(restored) == 1 and restored[0].read_text(encoding="utf-8") == "keep me"


def test_encrypted_backup_roundtrip_wrong_password_and_tamper(tmp_path):
    pytest.importorskip("cryptography")
    mod = _load("backup_vault", "scripts/backup_vault.py")
    vault = _make_vault(tmp_path)

    archive = mod.backup(
        vault,
        tmp_path / "backups",
        encrypt=True,
        password="correct horse battery staple",
    )
    assert archive.name.endswith(".tar.gz.enc") and mod.is_encrypted(archive)
    raw = archive.read_bytes()
    assert raw.startswith(b"HVENC1\n")
    assert b"keep me" not in raw  # ciphertext only
    assert archive in mod.list_archives(tmp_path / "backups")

    with pytest.raises(SystemExit):
        mod.list_contents(archive)  # encrypted and no password
    with pytest.raises(SystemExit):
        mod.list_contents(archive, password="wrong password")

    names = mod.list_contents(archive, password="correct horse battery staple")
    assert any(name.endswith("01_Symptoms/keep.md") for name in names)

    report = mod.verify(archive, password="correct horse battery staple")
    assert report["ok"] is True and report["encrypted"] is True
    assert report["markdown_files"] == 1 and report["media_files"] == 1

    dest = mod.restore(
        archive,
        tmp_path / "restored",
        password="correct horse battery staple",
    )
    restored = list(dest.rglob("keep.md"))
    assert len(restored) == 1 and restored[0].read_text(encoding="utf-8") == "keep me"

    # A flipped byte fails GCM authentication.
    tampered = tmp_path / "backups" / "tampered.tar.gz.enc"
    corrupted = bytearray(raw)
    corrupted[len(corrupted) // 2] ^= 0xFF
    tampered.write_bytes(bytes(corrupted))
    with pytest.raises(SystemExit):
        mod.verify(tampered, password="correct horse battery staple")


def test_backup_task_and_launchd_files_exist_and_reference_encryption():
    task = (REPO_ROOT / "scripts" / "backup_task.ps1").read_text(encoding="utf-8")
    assert "--encrypt" in task and "--password-file" in task
    assert "Register-ScheduledTask" in task

    plist = (
        REPO_ROOT / "companions" / "launchd" / "com.healthvault.backup.plist"
    ).read_text(encoding="utf-8")
    assert "<key>StartCalendarInterval</key>" in plist
    assert "<key>Hour</key>" in plist and "<key>Minute</key>" in plist
    assert "<string>--encrypt</string>" in plist
    assert "backup_vault.py" in plist
    # The file must be well-formed XML even with placeholders.
    import xml.etree.ElementTree as ET

    ET.fromstring(plist)


# --- Feature 4: smoke-test helpers ------------------------------------------
def test_smoke_local_helpers():
    mod = _load("smoke_local", "scripts/smoke_local.py")
    png = mod._minimal_png()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert png.endswith(b"IEND\xaeB`\x82")
    assert b"IHDR" in png and b"IDAT" in png

    # The Hub's magic-byte sniffer accepts this generated PNG.
    from app.api.ingest import sniff_ok

    assert sniff_ok(".png", png[:16]) is True

    assert 1024 <= mod._free_port() <= 65535


def test_e2e_workflow_and_playwright_files_exist():
    for rel in (
        ".github/workflows/e2e.yml",
        "frontend/playwright.config.mjs",
        "frontend/e2e/healthvault.spec.ts",
        "docs/TESTING.md",
    ):
        assert (REPO_ROOT / rel).is_file(), rel
    workflow = (REPO_ROOT / ".github/workflows/e2e.yml").read_text(encoding="utf-8")
    assert "playwright install" in workflow
    assert "npm ci" in workflow
    spec = (REPO_ROOT / "frontend/e2e/healthvault.spec.ts").read_text(encoding="utf-8")
    assert spec.count("page.route(") >= 3
