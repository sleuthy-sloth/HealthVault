"""Report photo embedding: base64 data URIs in offline HTML/PDF, caps, toggle."""
from __future__ import annotations

import base64
import datetime as dt
import struct
import zlib

from app.config import get_settings
from app.services import report_generator as rg
from app.services import vault as v


def _png_bytes(width: int = 1, height: int = 1) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    idat = chunk(b"IDAT", zlib.compress(raw))
    return signature + ihdr + idat + chunk(b"IEND", b"")


def _write_media(settings, name: str, data: bytes) -> str:
    media = settings.vault / "03_Media" / "2026-12" / name
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(data)
    return f"03_Media/2026-12/{name}"


def _seed(settings, media_links: list[str]) -> None:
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
        settings.vault / "01_Symptoms" / "after.md",
        {
            "id": "sym_new",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 17, 14, 30),
            "severity": 6,
            "body_systems": ["neurological"],
            "raw_description": "Tingling with a visible rash",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "related_media": media_links,
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )


def test_embeds_linked_photo_in_offline_html_and_keeps_markdown_links(settings):
    png = _png_bytes()
    rel = _write_media(settings, "rash.png", png)
    _seed(settings, [f"[[{rel}]]"])

    result = rg.generate_report(settings, "prov_001", embed_images=True)
    assert result["embedded_images"] == 1
    assert result["skipped_images"] == []

    meta, md_body = v.read_note(settings.vault / result["markdown_path"])
    # Markdown keeps its existing links and never gets base64 blobs.
    assert f"[[{rel}]]" in md_body
    assert "data:image/" not in md_body
    assert meta.get("embedded_images") == 1 and meta.get("embedded_skipped") == 0

    html = (settings.vault / result["html_path"]).read_text(encoding="utf-8")
    expected_b64 = base64.b64encode(png).decode("ascii")
    assert "img-src data:" in html
    assert "default-src 'none'" in html and "style-src 'unsafe-inline'" in html
    assert '<figure class="embedded-photo">' in html
    assert f'src="data:image/png;base64,{expected_b64}"' in html
    assert "<figcaption>rash.png</figcaption>" in html
    assert "1 photo from symptoms since the last visit is embedded below" in html
    # No network fetches: no scripts, no external src/link.
    assert "<script" not in html.lower()
    assert "<link" not in html.lower()
    assert 'src="http' not in html

    reports = rg.list_reports(settings.vault)
    assert reports[0]["embedded_images"] == 1
    assert reports[0]["embedded_skipped"] == 0


def test_per_report_toggle_off_leaves_html_without_images(settings):
    png = _png_bytes()
    rel = _write_media(settings, "rash.png", png)
    _seed(settings, [f"[[{rel}]]"])

    result = rg.generate_report(settings, "prov_001", embed_images=False)
    assert result["embedded_images"] == 0
    assert result["skipped_images"] == []

    _meta, md_body = v.read_note(settings.vault / result["markdown_path"])
    assert f"[[{rel}]]" in md_body

    html = (settings.vault / result["html_path"]).read_text(encoding="utf-8")
    assert "data:image/" not in html
    assert "<figure" not in html
    assert "Embedded photos" not in html
    assert f"[[{rel}]]" in html


def test_size_caps_and_unreadable_links_are_skipped_with_reasons(settings, monkeypatch):
    small = _png_bytes()
    big = b"\x89PNG\r\n\x1a\n" + b"x" * 4000
    rel_small1 = _write_media(settings, "small1.png", small)
    rel_small2 = _write_media(settings, "small2.png", small)
    rel_big = _write_media(settings, "big.png", big)
    rel_heic = _write_media(settings, "note.heic", b"\x00\x00\x00\x18ftypheic")
    _seed(
        settings,
        [
            f"[[{rel_small1}]]",
            f"[[{rel_small2}]]",
            f"[[{rel_big}]]",
            f"[[{rel_heic}]]",
            "[[03_Media/2026-12/missing.png]]",
            "[[../SPEC.md]]",
        ],
    )

    # Per-image cap: small fits, big is skipped; total cap fits both small ones.
    monkeypatch.setenv("REPORT_EMBED_MAX_IMAGE_MB", str((len(small) + 50) / (1024 * 1024)))
    monkeypatch.setenv("REPORT_EMBED_MAX_TOTAL_MB", str((len(small) * 2 + 50) / (1024 * 1024)))
    tuned = get_settings()
    result = rg.generate_report(tuned, "prov_001", embed_images=True)

    assert result["embedded_images"] == 2
    reasons = {item["filename"]: item["reason"] for item in result["skipped_images"]}
    assert "larger than" in reasons["big.png"]
    assert "not embedded" in reasons["note.heic"]
    assert reasons["missing.png"] == "file not found"
    assert any(
        "outside 03_Media/" in item["reason"] for item in result["skipped_images"]
    )
    html = (settings.vault / result["html_path"]).read_text(encoding="utf-8")
    assert "<h2>Embedded photos</h2>" in html
    assert "<p class=\"embedded-skipped\">Not embedded:</p>" in html
    assert "big.png" in html and "note.heic" in html
    assert "2 photos from symptoms since the last visit are embedded below" in html

    # Total cap: only the first small photo fits; the second is skipped.
    monkeypatch.setenv("REPORT_EMBED_MAX_IMAGE_MB", "1")
    monkeypatch.setenv("REPORT_EMBED_MAX_TOTAL_MB", str((len(small) + 10) / (1024 * 1024)))
    tuned_total = get_settings()
    result_total = rg.generate_report(tuned_total, "prov_001", embed_images=True)
    assert result_total["embedded_images"] == 1
    assert any(
        "total embedded size cap" in item["reason"]
        for item in result_total["skipped_images"]
    )


def test_generate_report_api_accepts_embed_toggle(api_client, settings, sample_provider):
    png = _png_bytes()
    rel = _write_media(settings, "rash.png", png)
    v.write_note(
        settings.vault / "01_Symptoms" / "after.md",
        {
            "id": "sym_new",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 17, 14, 30),
            "severity": 6,
            "raw_description": "Tingling with a visible rash",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "related_media": [f"[[{rel}]]"],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )

    embedded = api_client.post("/api/reports/generate/prov_001", json={})
    assert embedded.status_code == 200
    data = embedded.json()
    assert data["embedded_images"] == 1
    assert data["skipped_images"] == []
    html = (settings.vault / data["html_path"]).read_text(encoding="utf-8")
    assert "data:image/png;base64," in html

    off = api_client.post("/api/reports/generate/prov_001", json={"embed_images": False})
    assert off.status_code == 200
    off_data = off.json()
    assert off_data["embedded_images"] == 0 and off_data["skipped_images"] == []
    off_html = (settings.vault / off_data["html_path"]).read_text(encoding="utf-8")
    assert "data:image/" not in off_html
