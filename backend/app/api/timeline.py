"""GET /api/timeline?months=3|6|12 — local vault timeline data."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ..config import Settings, get_settings
from ..services.timeline import build_timeline

router = APIRouter(tags=["timeline"])


@router.get("/timeline")
def timeline_route(
    months: int = Query(default=6, description="Date range in months: 3, 6 or 12"),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        return build_timeline(settings, months=months)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
