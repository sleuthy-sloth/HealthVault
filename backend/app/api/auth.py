"""Authentication for the Hub API: shared-secret token + browser session cookie.

Policy (secure by default, local dev still works):

- ``HEALTHVAULT_TOKEN`` set: every protected ``/api/*`` request (and the API
  docs, when enabled) must present either
  - the token via ``X-HealthVault-Token`` header or
    ``Authorization: Bearer <token>`` (iOS Shortcuts, Mac daemon, curl), or
  - a valid browser session cookie.

  The browser session is a short-lived, stateless, HMAC-signed cookie
  (``HttpOnly``, ``SameSite=Strict``, ``Path=/``, ``Max-Age`` = session TTL).
  ``POST /api/auth/session`` exchanges ``HEALTHVAULT_TOKEN`` for the cookie;
  ``POST /api/auth/logout`` clears it. The raw token is never stored in the
  cookie or in browser storage, and page scripts cannot read the cookie.
  Rotating ``HEALTHVAULT_TOKEN`` invalidates all existing sessions.
- ``HEALTHVAULT_TOKEN`` unset: only loopback clients may call the API;
  anything else is rejected. NOTE: ``tailscale serve`` proxies requests
  from loopback, so this mode is NOT safe to expose — set a token first.

The auth endpoints themselves (``/api/auth/session`` GET status + POST
sign-in, ``/api/auth/logout`` POST) are reachable without a session so a
browser can sign in / sign out and the UI can show a clear state.

CORS preflight (OPTIONS) is handled by the CORS middleware, which wraps
this one, so preflights never reach auth.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from ..config import Settings, get_settings, is_loopback_host
from ..models.schemas import SessionSignInRequest

log = logging.getLogger("healthvault.auth")

PROTECTED_PREFIXES = ("/api/",)
PROTECTED_PATHS = {"/api", "/docs", "/redoc", "/openapi.json"}
_PUBLIC_AUTH_PATHS = {"/api/auth/session", "/api/auth/logout"}

SESSION_COOKIE_NAME = "healthvault_session"
_SESSION_PREFIX = "v1"

_TOKEN_MISSING = (
    "Missing or invalid HealthVault session or token. Sign in in the header, "
    "or send the token as the X-HealthVault-Token header or Authorization: Bearer."
)
_TOKEN_EXPIRED = (
    "HealthVault session expired. Sign in again in the header, or send the "
    "token as the X-HealthVault-Token header or Authorization: Bearer."
)

router = APIRouter(prefix="/auth", tags=["auth"])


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
    return path in PROTECTED_PATHS or path.startswith(PROTECTED_PREFIXES)


def _is_public_auth_path(path: str) -> bool:
    return path.rstrip("/") in _PUBLIC_AUTH_PATHS


# --- stateless signed session cookie ----------------------------------------
def _session_key(token: str) -> bytes:
    """Derive the signing key from the configured token (rotation kills sessions)."""
    return hmac.new(
        token.encode("utf-8"), b"healthvault-session-key-v1", hashlib.sha256
    ).digest()


def _sign(token: str, exp: int) -> str:
    message = f"{_SESSION_PREFIX}.{exp}".encode("ascii")
    return hmac.new(_session_key(token), message, hashlib.sha256).hexdigest()


def issue_session_token(
    token: str, ttl_seconds: int, *, now_ts: float | None = None
) -> tuple[str, int]:
    """Return (cookie value, expiry unix timestamp). Opaque: contains no token."""
    now_ts = time.time() if now_ts is None else now_ts
    ttl_seconds = max(1, int(ttl_seconds))
    exp = int(now_ts) + ttl_seconds
    return f"{_SESSION_PREFIX}.{exp}.{_sign(token, exp)}", exp


def inspect_session_token(
    value: str | None, token: str, *, now_ts: float | None = None
) -> str:
    """Return ``valid``, ``expired``, ``invalid`` or ``missing``."""
    if not value:
        return "missing"
    parts = value.split(".")
    if len(parts) != 3 or parts[0] != _SESSION_PREFIX:
        return "invalid"
    try:
        exp = int(parts[1])
    except ValueError:
        return "invalid"
    if not hmac.compare_digest(parts[2], _sign(token, exp)):
        return "invalid"
    now_ts = time.time() if now_ts is None else now_ts
    if now_ts >= exp:
        return "expired"
    return "valid"


def _session_expiry(value: str | None) -> int | None:
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3 or parts[0] != _SESSION_PREFIX:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def _iso_utc(ts: int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def set_session_cookie(response: Response, settings: Settings, token: str) -> int:
    ttl = settings.session_ttl
    value, exp = issue_session_token(token, ttl)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=value,
        max_age=ttl,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.session_cookie_secure,
    )
    return exp


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.session_cookie_secure,
    )


# --- request auth state ------------------------------------------------------
def auth_state(request: Request, settings: Settings) -> dict[str, Any]:
    """Describe how (or whether) this request is authenticated.

    ``reason`` is one of: loopback | not_loopback | header | cookie |
    missing | expired | invalid.
    """
    token = settings.auth_token
    if token is None:
        client_host = request.client.host if request.client else None
        loopback = is_loopback_host(client_host)
        return {
            "authenticated": loopback,
            "method": "loopback" if loopback else None,
            "token_configured": False,
            "expired": False,
            "reason": "loopback" if loopback else "not_loopback",
            "expires_at": None,
        }

    presented = _presented_token(request)
    if presented is not None and hmac.compare_digest(presented, token):
        return {
            "authenticated": True,
            "method": "header",
            "token_configured": True,
            "expired": False,
            "reason": "header",
            "expires_at": None,
        }

    cookie_value = request.cookies.get(SESSION_COOKIE_NAME)
    state = inspect_session_token(cookie_value, token)
    if state == "valid":
        return {
            "authenticated": True,
            "method": "cookie",
            "token_configured": True,
            "expired": False,
            "reason": "cookie",
            "expires_at": _iso_utc(_session_expiry(cookie_value)),
        }
    return {
        "authenticated": False,
        "method": None,
        "token_configured": True,
        "expired": state == "expired",
        "reason": state,
        "expires_at": None,
    }


# --- endpoints ---------------------------------------------------------------
@router.get("/session")
def session_status(request: Request, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Current sign-in state for this request (also used by the UI on load)."""
    return auth_state(request, settings)


@router.post("/session")
def session_sign_in(
    request: Request,
    response: Response,
    payload: SessionSignInRequest | None = None,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Exchange HEALTHVAULT_TOKEN for a short HttpOnly, SameSite=Strict session."""
    token = settings.auth_token
    if token is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "HEALTHVAULT_TOKEN is not configured on the Hub; loopback access "
                "needs no sign-in."
            ),
        )
    presented = ""
    if payload is not None and payload.token:
        presented = payload.token.strip()
    if not presented:
        presented = (_presented_token(request) or "").strip()
    if not presented or not hmac.compare_digest(presented, token):
        raise HTTPException(
            status_code=401,
            detail="Token does not match HEALTHVAULT_TOKEN on the Hub.",
        )
    exp = set_session_cookie(response, settings, token)
    return {
        "authenticated": True,
        "method": "cookie",
        "token_configured": True,
        "expired": False,
        "reason": "cookie",
        "expires_at": _iso_utc(exp),
    }


@router.post("/logout")
def session_logout(
    response: Response, settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    """Clear the session cookie (always succeeds; a stale cookie is harmless)."""
    clear_session_cookie(response, settings)
    return {"signed_out": True, "authenticated": False}


# --- middleware --------------------------------------------------------------
class TokenAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not _is_protected(path) or _is_public_auth_path(path):
            return await call_next(request)

        settings = get_settings()
        token = settings.auth_token
        client_host = request.client.host if request.client else None

        if token is not None:
            state = auth_state(request, settings)
            if state["authenticated"]:
                return await call_next(request)
            detail = _TOKEN_EXPIRED if state["expired"] else _TOKEN_MISSING
            return JSONResponse(
                status_code=401,
                content={"detail": detail},
                headers={"WWW-Authenticate": "Bearer"},
            )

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
