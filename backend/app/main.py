"""HealthVault Hub — FastAPI entry point.

Run from backend/:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import calendar as calendar_api
from .api import graph as graph_api
from .api import health as health_api
from .api import ingest as ingest_api
from .api import media as media_api
from .api import reports as reports_api
from .config import get_settings
from .services import terminology
from .services.vault import ensure_vault

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("healthvault")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    try:
        ensure_vault(settings.vault)
    except Exception:
        log.exception("Could not create vault directories at %s", settings.vault)

    watcher = None
    if settings.watcher_enabled:
        try:
            from .services.watcher import InboxWatcher

            watcher = InboxWatcher(settings)
            watcher.start()
        except Exception:
            log.exception("Inbox watcher failed to start")
            watcher = None
    app.state.watcher = watcher
    try:
        yield
    finally:
        if watcher is not None:
            try:
                watcher.stop()
            except Exception:
                pass


def create_app() -> FastAPI:
    app = FastAPI(
        title="HealthVault Hub",
        description=(
            "Local-first personal health knowledge graph & clinical advocacy hub. "
            + terminology.DISCLAIMER
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|100\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health_api.router, prefix="/api")
    app.include_router(ingest_api.router, prefix="/api")
    app.include_router(graph_api.router, prefix="/api")
    app.include_router(reports_api.router, prefix="/api")
    app.include_router(media_api.router, prefix="/api")
    app.include_router(calendar_api.router, prefix="/api")

    @app.get("/")
    def root() -> dict:
        return {
            "name": "HealthVault Hub",
            "docs": "/docs",
            "health": "/api/health",
            "disclaimer": terminology.DISCLAIMER,
        }

    return app


app = create_app()
