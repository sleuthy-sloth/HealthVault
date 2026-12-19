"""Local-first configuration and the hard local-host guard.

Everything that performs inference must resolve to a local/private/Tailscale host.
"""
from __future__ import annotations

import ipaddress
from pathlib import Path
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

_LOCAL_HOSTNAMES = {"localhost", "host.docker.internal"}
_TAILSCALE_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class CloudEgressError(RuntimeError):
    """Raised when an inference endpoint would leave the local network."""


def is_local_host(host: str | None) -> bool:
    if not host:
        return False
    h = host.strip().strip("[]").lower()
    if h in _LOCAL_HOSTNAMES:
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return True
    # Tailscale assigns CGNAT addresses; Python's is_private is False for these.
    return isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_CGNAT


def is_loopback_host(host: str | None) -> bool:
    """True only for loopback clients (127.0.0.0/8, ::1, 'localhost')."""
    if not host:
        return False
    h = host.strip().strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def assert_local_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise CloudEgressError(f"Unsupported inference URL scheme: {url}")
    if not is_local_host(parsed.hostname):
        raise CloudEgressError(f"Non-local inference endpoint blocked: {url}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    vault_path: Path = Path("HealthVault")
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:14b"
    vision_model: str = "llama3.2-vision"
    embed_model: str = "nomic-embed-text"
    whisper_model: str = "small"

    lancedb_path: Path = Path("_data/lancedb")
    graph_db_path: Path = Path("_data/graph.db")

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    calendar_ics: Path | None = None
    watcher_enabled: bool = True

    # Optional read-only CalDAV sync (Reports -> Import from calendar).
    # CALDAV_URL is the calendar collection URL; CALDAV_USERNAME and
    # CALDAV_PASSWORD (an app-specific password) live in the git-ignored .env
    # and are sent only as HTTP Basic auth to that host. Leave all three
    # unset to keep the Hub fully offline (ICS file import still works).
    caldav_url: str | None = None
    caldav_username: str | None = None
    caldav_password: str | None = None
    caldav_timeout_seconds: float = 20.0

    # Shared-secret token for the Hub API (env HEALTHVAULT_TOKEN).
    # When set, every protected /api/* request must present it as the
    # X-HealthVault-Token header or Authorization: Bearer, OR carry a valid
    # browser session cookie (POST /api/auth/session exchanges this token
    # for a short-lived HttpOnly, SameSite=Strict cookie). When unset, only
    # loopback clients are allowed — which means `tailscale serve` (proxied
    # from loopback) would bypass that check, so ALWAYS set a token before
    # exposing the Hub beyond this machine. Generate one with e.g.
    #   python -c "import secrets; print(secrets.token_urlsafe(32))"
    healthvault_token: str | None = None

    # Browser session cookie lifetime in seconds (env SESSION_TTL_SECONDS).
    # Default 12 hours; clamped to 60..86400.
    session_ttl_seconds: int = 12 * 3600
    # Set SESSION_COOKIE_SECURE=true when all browser access is HTTPS
    # (recommended with `tailscale serve`); the default keeps
    # http://127.0.0.1:3000 development working.
    session_cookie_secure: bool = False

    # Report photo embedding (base64 data URIs in the offline HTML + PDF):
    # per-image and total raw-byte caps (env REPORT_EMBED_MAX_IMAGE_MB /
    # REPORT_EMBED_MAX_TOTAL_MB). Photos over a cap are skipped and listed
    # in the report; the Markdown always keeps its existing links.
    report_embed_max_image_mb: float = 5.0
    report_embed_max_total_mb: float = 12.0

    # Comma-separated exact CORS origins for the frontend
    # (env CORS_ORIGINS). Loopback + Tailscale CGNAT origins are also
    # allowed by regex in main.py; credentials are never allowed.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # faster-whisper: by default the model is downloaded from Hugging Face
    # on first use (no PHI leaves, but it is a network call). Pre-download
    # the model, then set WHISPER_LOCAL_FILES_ONLY=true (and optionally
    # WHISPER_MODEL_PATH to a local model directory) for fully offline use.
    whisper_local_files_only: bool = False
    whisper_model_path: Path | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def auth_token(self) -> str | None:
        token = (self.healthvault_token or "").strip()
        return token or None

    @property
    def session_ttl(self) -> int:
        """Session lifetime in seconds, clamped to 60s..24h."""
        return max(60, min(24 * 3600, int(self.session_ttl_seconds)))

    @property
    def report_embed_max_image_bytes(self) -> int:
        try:
            mb = float(self.report_embed_max_image_mb)
        except (TypeError, ValueError):
            mb = 5.0
        return max(0, int(mb * 1024 * 1024))

    @property
    def report_embed_max_total_bytes(self) -> int:
        try:
            mb = float(self.report_embed_max_total_mb)
        except (TypeError, ValueError):
            mb = 12.0
        return max(0, int(mb * 1024 * 1024))

    def _resolve(self, p: Path) -> Path:
        p = Path(p).expanduser()
        return p if p.is_absolute() else (REPO_ROOT / p)

    @property
    def vault(self) -> Path:
        return self._resolve(self.vault_path)

    @property
    def lancedb(self) -> Path:
        return self._resolve(self.lancedb_path)

    @property
    def graph_db(self) -> Path:
        return self._resolve(self.graph_db_path)

    @property
    def calendar_file(self) -> Path | None:
        return self._resolve(self.calendar_ics) if self.calendar_ics else None


def get_settings() -> Settings:
    """Fresh settings per call so tests can override env vars freely."""
    return Settings()
