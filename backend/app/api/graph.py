"""GET /api/graph, GET /api/graph/node/{id}, POST /api/graph/rebuild"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi import Path as PathParam

from ..config import Settings, get_settings
from ..models.schemas import GraphRebuildRequest
from ..services.graph_store import connect, get_graph, get_node_detail, init_db, rebuild_graph
from ..services.vector_store import VectorStore
from ..services.llm import LLMUnavailable
from .deps import get_llm

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get("")
def graph_route(settings: Settings = Depends(get_settings)) -> dict:
    conn = connect(settings.graph_db)
    try:
        init_db(conn)
        data = get_graph(conn)
    finally:
        conn.close()
    return {
        "nodes": data["nodes"],
        "edges": data["edges"],
        "counts": {
            "nodes": len(data["nodes"]),
            "edges": len(data["edges"]),
            "by_type": _count_by(data["nodes"], "type"),
            "by_edge_type": _count_by(data["edges"], "type"),
        },
    }


@router.get("/node/{node_id}")
def node_route(node_id: str = PathParam(..., max_length=200), settings: Settings = Depends(get_settings)) -> dict:
    conn = connect(settings.graph_db)
    try:
        init_db(conn)
        node = get_node_detail(conn, node_id)
    finally:
        conn.close()
    if node is None:
        raise HTTPException(status_code=404, detail=f"Node not found: {node_id}")
    return node


@router.post("/rebuild")
def rebuild_route(payload: GraphRebuildRequest | None = None, settings: Settings = Depends(get_settings)) -> dict:
    payload = payload or GraphRebuildRequest()
    client = get_llm(settings)
    llm = None
    if client is not None:
        try:
            if client.available():
                llm = client
        except Exception:
            llm = None
    store = VectorStore(settings.lancedb)
    try:
        stats = rebuild_graph(
            settings,
            llm=llm,
            vector_store=store,
            threshold=payload.threshold,
            max_semantic=payload.max_semantic,
        )
    except LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        if llm is not None:
            try:
                llm.close()
            except Exception:
                pass
    return {"status": "rebuilt", **stats}


def _count_by(items: list[dict], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        k = str(item.get(key) or "unknown")
        counts[k] = counts.get(k, 0) + 1
    return counts
