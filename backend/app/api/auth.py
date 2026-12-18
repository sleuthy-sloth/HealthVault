"""Shared-secret token auth for the Hub API.

Policy (secure by default, local dev still works):

- HEALTHVAULT_TOKEN set: every /api/* request (and the API docs, when
  enabled) must present the token via the ``X-HealthVault-Token`` header
  or ``Authorization: Bearer <token>``. Compared in constant time.
- HEALTHVAULT_TOKEN unset: only loopback clients may call the API;
  anything else is rejected. NOTE: ``tailscale serve`` proxies requests
  from loopback, so this mode is NOT safe to expose — set a token first.

CORS preflight (OPTIONS) is handled by the CORS middleware, which wraps
this one, so preflights never reach auth.
"""
from __future__ import annotations

import hmac
import logging

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from ..config import get_settings, is_loopback_host

log = logging.getLogger("healthvault.auth")

_PROTECTED_PREFIXES = ("/api/",)
_PROTECTED_PATHS = {"/api", "/docs", "/redoc", "/openapi.json"}


def _presented_token(request: Request) -> str | None:
    header = request.headers.get("x-healthvault-token")
    if header and header.strip():
        return header.strip()
    auth = request.headers.get("authorization") or ""
    scheme, _, value = auth.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def _is_protected(path: str) -> bool:
    return path in _PROTECTED_PATHS or path.startswith(_PROTECTED_PREFIXES)


class TokenAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not _is_protected(request.url.path):
            return await call_next(request)

        settings = get_settings()
        token = settings.auth_token
        client_host = request.client.host if request.client else None

        if token is not None:
            presented = _presented_token(request)
            if presented is None or not hmac.compare_digest(presented, token):
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": (
                            "Missing or invalid HealthVault token. Send it as the "
                            "X-HealthVault-Token header or Authorization: Bearer."
                        )
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return await call_next(request)

        # No token configured: loopback only.
        if is_loopback_host(client_host):
            return await call_next(request)
        log.warning(
            "Rejected non-loopback API request from %s: HEALTHVAULT_TOKEN is not set.",
            client_host,
        )
        return JSONResponse(
            status_code=403,
            content={
                "detail": (
                    "HealthVault token is not configured, so the API only accepts "
                    "loopback clients. Set HEALTHVAULT_TOKEN in .env to allow "
                    "authenticated access from other devices."
                )
            },
        )
