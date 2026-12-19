"""Session sign-in: POST /api/auth/session -> HttpOnly, SameSite=Strict cookie."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.api import auth as auth_mod
from app.config import Settings

TOKEN = "session-test-token-0123456789abcdef"
COOKIE = auth_mod.SESSION_COOKIE_NAME


def _client(monkeypatch, settings, *, token: str | None = TOKEN, host: str = "100.64.0.10"):
    if token is None:
        monkeypatch.delenv("HEALTHVAULT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("HEALTHVAULT_TOKEN", token)
    monkeypatch.delenv("SESSION_TTL_SECONDS", raising=False)
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    from app.main import create_app

    return TestClient(create_app(), client=(host, 50000))


def test_session_sign_in_sets_httponly_strict_cookie_and_grants_access(monkeypatch, settings):
    with _client(monkeypatch, settings) as client:
        # Protected routes need auth before sign-in.
        assert client.get("/api/health").status_code == 401

        status = client.get("/api/auth/session")
        assert status.status_code == 200
        data = status.json()
        assert data["authenticated"] is False
        assert data["token_configured"] is True
        assert data["expired"] is False
        assert data["reason"] == "missing"

        # Wrong token rejected.
        bad = client.post("/api/auth/session", json={"token": "wrong"})
        assert bad.status_code == 401
        assert "HEALTHVAULT_TOKEN" in bad.json()["detail"]

        resp = client.post("/api/auth/session", json={"token": TOKEN})
        assert resp.status_code == 200
        body = resp.json()
        assert body["authenticated"] is True
        assert body["method"] == "cookie"
        assert body["expires_at"]
        expires = datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00"))
        assert expires > datetime.now(timezone.utc)

        set_cookie = resp.headers["set-cookie"]
        lower = set_cookie.lower()
        assert f"{COOKIE}=" in lower
        assert "httponly" in lower
        assert "samesite=strict" in lower
        assert "path=/" in lower
        assert "max-age=" in lower
        # The raw shared secret is never stored in the cookie (opaque signed value).
        cookie_value = set_cookie.split(";", 1)[0].split("=", 1)[1]
        assert TOKEN not in cookie_value
        assert cookie_value.startswith("v1.")

        # The cookie grants access without any header.
        assert client.get("/api/health").status_code == 200
        status2 = client.get("/api/auth/session").json()
        assert status2["authenticated"] is True
        assert status2["method"] == "cookie"
        assert status2["expires_at"] == body["expires_at"]

    # Header auth still works alongside sessions (Shortcuts, Mac daemon, curl).
    with _client(monkeypatch, settings) as client:
        assert client.get("/api/health", headers={"X-HealthVault-Token": TOKEN}).status_code == 200
        assert (
            client.get("/api/health", headers={"Authorization": f"Bearer {TOKEN}"}).status_code
            == 200
        )
        # The session body may be omitted when the token arrives as a header.
        r = client.post("/api/auth/session", headers={"X-HealthVault-Token": TOKEN})
        assert r.status_code == 200
        assert r.json()["method"] == "cookie"
        assert client.get("/api/health").status_code == 200
        status3 = client.get(
            "/api/health", headers={"X-HealthVault-Token": TOKEN}
        ).status_code
        assert status3 == 200


def test_expired_and_invalid_sessions_are_reported_and_rejected(monkeypatch, settings):
    now = time.time()
    expired_value, _exp = auth_mod.issue_session_token(TOKEN, 60, now_ts=now - 3600)
    valid_value, exp = auth_mod.issue_session_token(TOKEN, 60, now_ts=now)
    invalid_value = valid_value[:-1] + ("0" if valid_value[-1] != "0" else "1")

    # Unit level
    assert auth_mod.inspect_session_token(valid_value, TOKEN, now_ts=now) == "valid"
    assert auth_mod.inspect_session_token(valid_value, TOKEN, now_ts=exp + 1) == "expired"
    assert auth_mod.inspect_session_token(invalid_value, TOKEN, now_ts=now) == "invalid"
    assert auth_mod.inspect_session_token("not-a-session", TOKEN, now_ts=now) == "invalid"
    assert auth_mod.inspect_session_token(None, TOKEN, now_ts=now) == "missing"
    # Rotating the token invalidates old sessions.
    assert auth_mod.inspect_session_token(valid_value, "a-different-token", now_ts=now) == "invalid"

    with _client(monkeypatch, settings) as client:
        headers = {"Cookie": f"{COOKIE}={expired_value}"}
        status = client.get("/api/auth/session", headers=headers).json()
        assert status["authenticated"] is False
        assert status["expired"] is True
        assert status["reason"] == "expired"
        r = client.get("/api/health", headers=headers)
        assert r.status_code == 401
        assert "expired" in r.json()["detail"].lower()

        bad_headers = {"Cookie": f"{COOKIE}={invalid_value}"}
        status_bad = client.get("/api/auth/session", headers=bad_headers).json()
        assert status_bad["authenticated"] is False
        assert status_bad["expired"] is False
        assert status_bad["reason"] == "invalid"
        assert client.get("/api/health", headers=bad_headers).status_code == 401


def test_logout_clears_cookie_and_ends_browser_access(monkeypatch, settings):
    with _client(monkeypatch, settings) as client:
        assert client.post("/api/auth/session", json={"token": TOKEN}).status_code == 200
        assert client.get("/api/health").status_code == 200

        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        assert out.json()["signed_out"] is True
        clear_header = out.headers.get("set-cookie", "").lower()
        assert COOKIE in clear_header
        assert "max-age=0" in clear_header or "expires=" in clear_header

        # The browser cookie jar has dropped it; access needs signing in again.
        assert client.get("/api/health").status_code == 401
        status = client.get("/api/auth/session").json()
        assert status["authenticated"] is False


def test_session_endpoints_without_configured_token(monkeypatch, settings):
    with _client(monkeypatch, settings, token=None, host="127.0.0.1") as client:
        status = client.get("/api/auth/session").json()
        assert status["token_configured"] is False
        assert status["authenticated"] is True
        assert status["method"] == "loopback"
        r = client.post("/api/auth/session", json={"token": "anything"})
        assert r.status_code == 400
        assert "HEALTHVAULT_TOKEN" in r.json()["detail"]
        assert client.get("/api/health").status_code == 200
        assert client.post("/api/auth/logout").status_code == 200

    with _client(monkeypatch, settings, token=None, host="100.64.0.10") as client:
        status = client.get("/api/auth/session").json()
        assert status["token_configured"] is False
        assert status["authenticated"] is False
        assert status["reason"] == "not_loopback"
        # Auth endpoints stay reachable so the UI can show the state; data stays 403.
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/health").status_code == 403


def test_session_ttl_is_clamped_and_cookie_secure_flag(monkeypatch, settings):
    assert Settings(session_ttl_seconds=1).session_ttl == 60
    assert Settings(session_ttl_seconds=10**9).session_ttl == 24 * 3600
    assert Settings(session_ttl_seconds=3600).session_ttl == 3600

    monkeypatch.setenv("HEALTHVAULT_TOKEN", TOKEN)
    monkeypatch.setenv("SESSION_TTL_SECONDS", "300")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    from app.main import create_app

    with TestClient(create_app(), client=("100.64.0.10", 50000)) as client:
        r = client.post("/api/auth/session", json={"token": TOKEN})
        assert r.status_code == 200
        lower = r.headers["set-cookie"].lower()
        assert "max-age=300" in lower
        assert "secure" in lower
        assert "httponly" in lower and "samesite=strict" in lower
