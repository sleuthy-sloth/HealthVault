"""Shared API dependencies."""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..config import Settings, get_settings
from ..services.llm import OllamaClient

if TYPE_CHECKING:
    pass

__all__ = ["get_settings", "get_llm"]


def get_llm(settings: Settings) -> OllamaClient | None:
    """Local Ollama client, or None if the configured URL is not local."""
    try:
        return OllamaClient(settings)
    except Exception:
        return None
