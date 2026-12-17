"""Ingest pipeline + inbox watcher scheduling (no network, no Whisper needed)."""
from __future__ import annotations

import pytest

from app.services import pipeline
from app.services import vault as v
from app.services.watcher import InboxWatcher


def test_ingest_text_creates_note(settings):
    result = pipeline.ingest_text(
        settings, "I feel dizzy and my left hand is tingling after lunch."
    )
    assert result["kind"] == "text"
    path = settings.vault / result["path"]
    assert path.is_file() and path.parent.name == "01_Symptoms"
    meta, _body = v.read_note(path)
    assert meta["type"] == "symptom"
    assert meta["raw_description"].startswith("I feel dizzy")
    assert meta["clinical_terms"]
    assert meta["status"] == "processed"
    assert "not a medical diagnosis" in result["disclaimer"]


def test_ingest_text_rejects_empty(settings):
    with pytest.raises(ValueError):
        pipeline.ingest_text(settings, "   ")


def test_ingest_research_dedupes(settings):
    first = pipeline.ingest_research(settings, ["https://example.org/study-a"])
    assert len(first["created"]) == 1 and first["skipped"] == []
    second = pipeline.ingest_research(
        settings, ["https://example.org/study-a", "https://example.org/study-b"]
    )
    assert len(second["created"]) == 1
    assert second["skipped"] == ["https://example.org/study-a"]

    path = settings.vault / first["created"][0]["path"]
    meta, _ = v.read_note(path)
    assert meta["url"] == "https://example.org/study-a"
    assert meta["type"] == "research"
    assert meta["status"] == "captured"


def test_ingest_photo_copies_media_and_writes_note(settings, tmp_path):
    src = tmp_path / "rash.png"
    src.write_bytes(b"\x89PNG\r\n\x1a\n fake image bytes")
    result = pipeline.ingest_photo(settings, src, note="red patch on left cheek")
    assert result["kind"] == "photo"

    media = settings.vault / result["media"]
    assert media.is_file()
    assert media.parent.parent.name == "03_Media"
    assert result["description"] == "red patch on left cheek"

    meta, _ = v.read_note(settings.vault / result["path"])
    assert meta["raw_description"].startswith("red patch on left cheek")
    assert meta["related_media"] == [f"[[{result['media']}]]"]
    assert meta["source"] == "photo"


def test_process_inbox_text_moves_file(settings):
    inbox = settings.vault / "00_Inbox"
    dropped = inbox / "dump.txt"
    dropped.write_text("My joints ache and I feel exhausted.", encoding="utf-8")

    result = pipeline.process_inbox_file(settings, dropped)
    assert result["kind"] == "text"
    assert not dropped.exists()
    assert list((inbox / "_processed").glob("dump*.txt"))
    meta, _ = v.read_note(settings.vault / result["path"])
    assert meta["raw_description"].startswith("My joints ache")


def test_process_inbox_unsupported(settings):
    weird = settings.vault / "00_Inbox" / "weird.bin"
    weird.write_bytes(b"xx")
    with pytest.raises(ValueError):
        pipeline.process_inbox_file(settings, weird)


class ImmediateTimer:
    def __init__(self, interval, function, args=(), kwargs=None):
        self._function = function
        self._args = args
        self.cancelled = False

    def start(self):
        self._function(*self._args)

    def cancel(self):
        self.cancelled = True


def test_watcher_schedule_processes_supported_and_ignores_unknown(settings, monkeypatch):
    from app.services import watcher as watcher_mod

    monkeypatch.setattr(watcher_mod.threading, "Timer", ImmediateTimer)
    watcher = InboxWatcher(settings)
    inbox = settings.vault / "00_Inbox"

    bad = inbox / "file.bin"
    bad.write_bytes(b"x")
    watcher._schedule(bad)
    assert bad.exists()

    good = inbox / "voice-1.txt"
    good.write_text("Nausea and headache since morning.", encoding="utf-8")
    watcher._schedule(good)

    assert not good.exists()
    assert any(p.name.startswith("voice-1") for p in (inbox / "_processed").glob("*"))
    notes = list((settings.vault / "01_Symptoms").glob("*.md"))
    assert len(notes) == 1
    meta, _ = v.read_note(notes[0])
    assert "Nausea and headache" in meta["raw_description"]
