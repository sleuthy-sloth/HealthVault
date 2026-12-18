"""GET /api/health — Hub, vault, index, and Ollama status.

Authenticated like every /api/* route (token, or loopback-only when no
token is configured). Deliberately does not report the vault filesystem
path. ``local_only`` is computed from the configured inference host, not
hardcoded: it is True only when Ollama points at a local/private/Tailscale
host (the client also refuses non-local URLs outright).
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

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

    ollama_local = is_local_host(urlparse(settings.ollama_base_url).hostname)
    ollama: dict = {
        "url": settings.ollama_base_url,
        "local_host": ollama_local,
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
        # Computed, not asserted: inference is local only if the configured
        # Ollama host is local. (Sync services such as Obsidian Sync /
        # Tailscale are separate, documented exceptions — see README.)
        "local_only": ollama_local,
        "auth": {
            "token_configured": settings.auth_token is not None,
            "mode": "token" if settings.auth_token else "loopback-only",
        },
        "vault": {"exists": vault_ok, "missing_dirs": missing_dirs},
        "graph": graph,
        "vectors": vectors,
        "ollama": ollama,
        "watcher": {"enabled": settings.watcher_enabled, "running": bool(watcher is not None and watcher.running)},
        "disclaimer": terminology.DISCLAIMER,
    }
