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
