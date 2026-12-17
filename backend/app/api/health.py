"""GET /api/health — Hub, vault, index, and Ollama status."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request

from ..config import Settings, get_settings, is_local_host
from ..services import terminology
from ..services.graph_store import connect, get_graph, init_db
from ..services.vault import VAULT_SUBDIRS
from ..services.vector_store import VectorStore

router = APIRouter(tags=["health"])


@router.get("/health")
def health(request: Request, settings: Settings = Depends(get_settings)) -> dict:
    vault: Path = settings.vault
    vault_ok = vault.exists()
    missing_dirs = [sub for sub in VAULT_SUBDIRS if not (vault / sub).exists()]

    graph: dict = {"available": False, "nodes": 0, "edges": 0}
    try:
        conn = connect(settings.graph_db)
        init_db(conn)
        data = get_graph(conn)
        graph = {"available": True, "nodes": len(data["nodes"]), "edges": len(data["edges"])}
        conn.close()
    except Exception:
        pass

    vectors: dict = {"available": False, "count": 0}
    try:
        vectors = {"available": True, "count": VectorStore(settings.lancedb).count()}
    except Exception:
        pass

    ollama: dict = {
        "url": settings.ollama_base_url,
        "local_host": is_local_host(settings.ollama_base_url.split("://", 1)[-1].split("/")[0].rsplit(":", 1)[0]),
        "available": False,
        "models": {
            "llm": settings.llm_model,
            "vision": settings.vision_model,
            "embed": settings.embed_model,
            "whisper": settings.whisper_model,
        },
    }
    from .deps import get_llm

    client = get_llm(settings)
    if client is not None:
        try:
            ollama["available"] = bool(client.available())
        except Exception:
            pass
        finally:
            try:
                client.close()
            except Exception:
                pass

    watcher = getattr(request.app.state, "watcher", None)
    return {
        "status": "ok" if vault_ok and not missing_dirs else "degraded",
        "local_only": True,
        "vault": {"path": str(vault), "exists": vault_ok, "missing_dirs": missing_dirs},
        "graph": graph,
        "vectors": vectors,
        "ollama": ollama,
        "watcher": {"enabled": settings.watcher_enabled, "running": bool(watcher is not None and watcher.running)},
        "disclaimer": terminology.DISCLAIMER,
    }
