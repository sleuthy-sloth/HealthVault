"""Shared pytest fixtures: isolated temp vault/graph/vector paths and a test API client."""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
for p in (str(BACKEND_ROOT),):
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    vault = tmp_path / "HealthVault"
    monkeypatch.setenv("VAULT_PATH", str(vault))
    monkeypatch.setenv("LANCEDB_PATH", str(tmp_path / "lancedb"))
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "graph.db"))
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("WATCHER_ENABLED", "false")
    monkeypatch.delenv("CALENDAR_ICS", raising=False)
    monkeypatch.delenv("HEALTHVAULT_TOKEN", raising=False)

    from app.config import get_settings
    from app.services.vault import ensure_vault

    s = get_settings()
    ensure_vault(s.vault)
    return s


@pytest.fixture
def api_client(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app

    # Loopback client host: with no HEALTHVAULT_TOKEN set the API is
    # loopback-only, matching local development.
    with TestClient(create_app(), client=("127.0.0.1", 50000)) as client:
        yield client


@pytest.fixture
def sample_provider(settings):
    from app.services.vault import write_note

    path = settings.vault / "05_Providers" / "dr-jane-smith.md"
    write_note(
        path,
        {
            "id": "prov_001",
            "type": "provider",
            "name": "Dr. Jane Smith",
            "specialty": "Neurology",
            "last_visit": dt.date(2026, 9, 14),
            "next_visit": dt.date(2026, 12, 22),
            "focus_areas": ["neurological"],
        },
        "## Appointment notes\n",
    )
    return path


def load_repo_script(name: str, relative_path: str):
    path = REPO_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {relative_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def browser_sync():
    return load_repo_script("mac_browser_sync", "companions/mac_browser_sync.py")


@pytest.fixture
def notion_migrate():
    return load_repo_script("migrate_notion", "scripts/migrate_notion.py")
