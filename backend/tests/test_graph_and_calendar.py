"""Knowledge graph build (explicit / temporal / semantic edges) + ICS calendar sync."""
from __future__ import annotations

import datetime as dt
import math
import sqlite3

from app.services import calendar_sync
from app.services import graph_store
from app.services import vault as v


class FakeLLM:
    def available(self):
        return True

    def embed_one(self, text):
        low = text.lower()
        if any(k in low for k in ("tingl", "flush", "histamine", "paresthesia")):
            return [1.0, 0.0]
        return [0.0, 1.0]

    def why_relevant(self, a, b):
        return "Both notes mention flushing and tingling terms."


class FakeVectorStore:
    def __init__(self):
        self.rows = []

    def add(self, rows):
        self.rows.extend(rows)
        return len(rows)

    def search(self, vector, limit=5):
        out = []
        for row in self.rows:
            dot = sum(a * b for a, b in zip(vector, row["vector"]))
            na = math.sqrt(sum(a * a for a in vector))
            nb = math.sqrt(sum(b * b for b in row["vector"]))
            score = dot / (na * nb) if na and nb else 0.0
            out.append(
                {
                    "id": row["id"],
                    "text": row["text"],
                    "score": score,
                    "meta": row.get("meta", {}),
                }
            )
        out.sort(key=lambda x: -x["score"])
        return out[:limit]


def seed_vault(settings):
    when = dt.datetime(2026, 12, 17, 14, 30)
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
        "## Notes\n",
    )

    media = settings.vault / "03_Media" / "2026-12" / "photo.jpg"
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"\xff\xd8\xff fake jpeg")

    v.write_note(
        settings.vault / "01_Symptoms" / "2026-12-17-1430-tingling.md",
        {
            "id": "sym_001",
            "type": "symptom",
            "date": when,
            "severity": 6,
            "body_systems": ["neurological", "dermatological"],
            "raw_description": "Tingling in left fingers and flushed cheeks after lunch",
            "clinical_terms": [
                {"term": "Paresthesia of skin", "code_hint": "ICD-10: R20.2"}
            ],
            "related_meds": ["[[TestMed]]"],
            "related_media": ["[[03_Media/2026-12/photo.jpg]]"],
            "related_research": ["[[histamine-study]]"],
            "status": "processed",
        },
        "Body text about tingling.",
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
        "Research body.",
    )


def test_rebuild_creates_explicit_temporal_semantic_edges(settings):
    seed_vault(settings)
    store = FakeVectorStore()
    stats = graph_store.rebuild_graph(settings, llm=FakeLLM(), vector_store=store)

    assert stats["nodes"] == 4
    assert stats["explicit"] == 3  # meds + research + media YAML links
    assert stats["temporal"] == 1
    assert stats["semantic"] == 1

    conn = graph_store.connect(settings.graph_db)
    try:
        graph = graph_store.get_graph(conn)
        detail = graph_store.get_node_detail(conn, "sym_001")
        missing = graph_store.get_node_detail(conn, "nope")
    finally:
        conn.close()

    edges = graph["edges"]
    assert any(
        e["type"] == "explicit" and e["source"] == "sym_001" and e["target"] == "med_001"
        for e in edges
    )
    assert any(
        e["type"] == "explicit" and e["source"] == "sym_001" and e["target"] == "res_001"
        for e in edges
    )
    media_edges = [e for e in edges if e["type"] == "media"]
    assert len(media_edges) == 1
    assert media_edges[0]["target"].startswith("media_")
    temporal = [e for e in edges if e["type"] == "temporal"]
    assert len(temporal) == 1
    assert temporal[0]["source"] == "sym_001" and temporal[0]["target"] == "med_001"
    assert "72h" in temporal[0]["label"]
    semantic = [e for e in edges if e["type"] == "semantic"]
    assert len(semantic) == 1
    assert semantic[0]["target"] == "res_001"
    assert semantic[0]["label"] == "Both notes mention flushing and tingling terms."

    assert detail is not None
    assert detail["label"].startswith("Tingling")
    assert any(e["type"] == "temporal" for e in detail["edges"])
    assert any(e["type"] == "semantic" for e in detail["edges"])
    assert any(e["neighbor_id"] == "med_001" for e in detail["related"])
    assert missing is None


def test_rebuild_without_llm_skips_semantic_edges(settings):
    seed_vault(settings)
    stats = graph_store.rebuild_graph(settings, llm=None, vector_store=None)
    assert stats["nodes"] == 4
    assert stats["semantic"] == 0
    assert stats["temporal"] == 1


def test_symptom_outside_72h_has_no_temporal_edge(settings):
    seed_vault(settings)
    path = settings.vault / "01_Symptoms" / "old.md"
    v.write_note(
        path,
        {
            "id": "sym_old",
            "type": "symptom",
            "date": dt.datetime(2026, 12, 1, 9, 0),
            "raw_description": "Dizziness long before the change",
            "related_meds": [],
            "related_media": [],
            "related_research": [],
            "status": "processed",
        },
        "Body",
    )
    stats = graph_store.rebuild_graph(settings, llm=None)
    assert stats["temporal"] == 1
    conn = graph_store.connect(settings.graph_db)
    try:
        graph = graph_store.get_graph(conn)
    finally:
        conn.close()
    old_edges = [e for e in graph["edges"] if e["source"] == "sym_old" and e["type"] == "temporal"]
    assert old_edges == []


def test_apply_calendar_updates_provider_dates(settings):
    provider = settings.vault / "05_Providers" / "dr-jane-smith.md"
    v.write_note(
        provider,
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2020, 1, 1),
            "next_visit": dt.date(2035, 1, 1),
            "focus_areas": ["neurological"],
        },
        "Notes",
    )

    today = dt.datetime.now().replace(microsecond=0)
    past = today - dt.timedelta(days=30)
    future = today + dt.timedelta(days=30)
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Neurology follow-up with Dr. Jane Smith\r\n"
        f"DTSTART:{past:%Y%m%dT%H%M%S}\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:2\r\nSUMMARY:Appointment: Jane Smith\r\n"
        f"DTSTART:{future:%Y%m%dT%H%M%S}\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:3\r\nSUMMARY:Dentist cleaning\r\n"
        f"DTSTART:{future:%Y%m%dT%H%M%S}\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    result = calendar_sync.apply_calendar(settings, ics)
    assert result["events"] == 3
    assert result["providers_updated"] == 1
    meta, _ = v.read_note(provider)
    assert str(meta["last_visit"])[:10] == past.date().isoformat()
    assert str(meta["next_visit"])[:10] == future.date().isoformat()


def test_parse_ics_unfolds_and_handles_dates():
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Long title\r\n"
        "  continued\r\nDTSTART;VALUE=DATE:20261222\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    events = calendar_sync.parse_ics(ics)
    assert len(events) == 1
    assert events[0]["summary"] == "Long title continued"
    assert events[0]["start"].date() == dt.date(2026, 12, 22)


def test_apply_calendar_without_file_returns_error(settings):
    result = calendar_sync.apply_calendar(settings, None)
    assert result["providers_updated"] == 0
    assert "error" in result


def test_invalid_sqlite_connect_is_ok(settings):
    conn = graph_store.connect(settings.graph_db)
    try:
        graph_store.init_db(conn)
        assert graph_store.get_graph(conn) == {"nodes": [], "edges": []}
    finally:
        conn.close()
    assert isinstance(sqlite3.sqlite_version, str)
