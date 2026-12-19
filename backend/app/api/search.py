"""GET /api/search?q=... — local vault text search with highlighted snippets."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ..config import Settings, get_settings
from ..services import search as search_service

router = APIRouter(tags=["search"])


@router.get("/search")
def search_route(
    q: str = Query(
        ...,
        min_length=1,
        max_length=search_service.MAX_QUERY_CHARS,
        description="Search terms (all terms must match; local vault only)",
    ),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        return search_service.search_vault(settings, q)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
