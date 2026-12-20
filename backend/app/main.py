"""HealthVault Hub — FastAPI entry point.

Run from backend/:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import adherence as adherence_api
from .api import auth as auth_api
from .api import calendar as calendar_api
from .api import graph as graph_api
from .api import health as health_api
from .api import ingest as ingest_api
from .api import media as media_api
from .api import notes as notes_api
from .api import reports as reports_api
from .api import search as search_api
from .api import timeline as timeline_api
from .api import wallet_card as card_api
from .api.auth import TokenAuthMiddleware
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


# CORS origins: exact loopback origins from CORS_ORIGINS, plus loopback and
# Tailscale CGNAT (100.64.0.0/10 — note the second octet range 64-127, NOT
# all of 100.x) origins by regex. Credentials are not allowed cross-origin:
# the browser UI uses the same-origin Next proxy, where its HttpOnly session
# cookie is forwarded normally; auth is a session cookie or a token header.
_CORS_ORIGIN_REGEX = (
    r"^https?://("
    r"localhost|127\.0\.0\.1|\[::1\]"
    r"|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}"
    r")(:\d+)?$"
)


def create_app() -> FastAPI:
    settings = get_settings()
    token_configured = settings.auth_token is not None
    if not token_configured:
        log.warning(
            "HEALTHVAULT_TOKEN is not set: the API accepts loopback clients only. "
            "Set a token before exposing the Hub via Tailscale (tailscale serve "
            "proxies from loopback and would bypass the loopback check)."
        )
    elif len(settings.auth_token or "") < 16:
        log.warning("HEALTHVAULT_TOKEN is short (<16 chars); use a long random token.")

    app = FastAPI(
        title="HealthVault Hub",
        description=(
            "Local-first personal health knowledge graph & clinical advocacy hub. "
            + terminology.DISCLAIMER
        ),
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs are disabled when a token is configured (a browser
        # cannot attach the token header to the docs page); when no token is
        # set they remain available to loopback clients only (auth middleware).
        docs_url=None if token_configured else "/docs",
        redoc_url=None if token_configured else "/redoc",
        openapi_url=None if token_configured else "/openapi.json",
    )
    # Auth first, CORS second: Starlette wraps in reverse order, so CORS is
    # outermost and answers preflight OPTIONS before auth sees the request.
    app.add_middleware(TokenAuthMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=_CORS_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-HealthVault-Token"],
    )
    app.include_router(health_api.router, prefix="/api")
    app.include_router(ingest_api.router, prefix="/api")
    app.include_router(graph_api.router, prefix="/api")
    app.include_router(reports_api.router, prefix="/api")
    app.include_router(media_api.router, prefix="/api")
    app.include_router(calendar_api.router, prefix="/api")
    app.include_router(notes_api.router, prefix="/api")
    app.include_router(auth_api.router, prefix="/api")
    app.include_router(search_api.router, prefix="/api")
    app.include_router(timeline_api.router, prefix="/api")
    app.include_router(card_api.router, prefix="/api")
    app.include_router(adherence_api.router, prefix="/api")

    @app.get("/")
    def root() -> dict:
        return {
            "name": "HealthVault Hub",
            "docs": None if token_configured else "/docs",
            "health": "/api/health",
            "auth": (
                "token header or browser session cookie (sign in via /api/auth/session)"
                if token_configured
                else "loopback-only (set HEALTHVAULT_TOKEN)"
            ),
            "disclaimer": terminology.DISCLAIMER,
        }

    return app


app = create_app()
