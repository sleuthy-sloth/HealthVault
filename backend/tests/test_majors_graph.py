"""Majors integration: semantic edges survive Ollama-down rebuilds and the
global semantic budget is distributed round-robin across symptoms."""
from __future__ import annotations

import datetime as dt

from app.services import graph_store
from app.services import vault as v
from test_graph_and_calendar import FakeLLM, FakeVectorStore, seed_vault


class DownLLM(FakeLLM):
    def available(self):
        return False


def _semantic_edges(settings):
    conn = graph_store.connect(settings.graph_db)
    try:
        graph = graph_store.get_graph(conn)
    finally:
        conn.close()
    return [e for e in graph["edges"] if e["type"] == "semantic"]


def test_semantic_edges_preserved_when_llm_down(settings):
    seed_vault(settings)
    stats = graph_store.rebuild_graph(settings, llm=FakeLLM(), vector_store=FakeVectorStore())
    assert stats["semantic"] == 1

    # Rebuild with Ollama down: semantic link must not silently vanish.
    stats = graph_store.rebuild_graph(settings, llm=DownLLM(), vector_store=FakeVectorStore())
    assert stats["semantic"] == 1
    edges = _semantic_edges(settings)
    assert len(edges) == 1 and edges[0]["target"] == "res_001"

    # Rebuild with no LLM at all: still preserved.
    stats = graph_store.rebuild_graph(settings, llm=None, vector_store=None)
    assert stats["semantic"] == 1


def test_semantic_edges_dropped_when_note_deleted(settings):
    seed_vault(settings)
    graph_store.rebuild_graph(settings, llm=FakeLLM(), vector_store=FakeVectorStore())
    (settings.vault / "04_Research" / "histamine-study.md").unlink()
    stats = graph_store.rebuild_graph(settings, llm=None, vector_store=None)
    assert stats["semantic"] == 0
    assert _semantic_edges(settings) == []


def test_semantic_budget_round_robin(settings):
    # Three symptoms, two research notes, budget of 3: every symptom
    # should get its best edge before any symptom gets a second.
    for i in range(3):
        v.write_note(
            settings.vault / "01_Symptoms" / f"sym-{i}.md",
            {
                "id": f"sym_{i}",
                "type": "symptom",
                "date": dt.datetime(2026, 12, 17, 10, i),
                "raw_description": f"Tingling and flushing episode {i}",
                "status": "processed",
            },
            "Body",
        )
    for i in range(2):
        v.write_note(
            settings.vault / "04_Research" / f"res-{i}.md",
            {
                "id": f"res_{i}",
                "type": "research",
                "title": f"Histamine flushing study {i}",
                "summary": "Histamine, flushing, tingling.",
                "status": "captured",
            },
            "Body",
        )
    stats = graph_store.rebuild_graph(
        settings, llm=FakeLLM(), vector_store=FakeVectorStore(), max_semantic=3
    )
    assert stats["semantic"] == 3
    sources = {e["source"] for e in _semantic_edges(settings)}
    assert sources == {"sym_0", "sym_1", "sym_2"}
