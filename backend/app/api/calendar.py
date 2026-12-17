"""POST /api/calendar/import — read-only ICS date sync for providers."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..config import Settings, get_settings
from ..models.schemas import CalendarImportRequest
from ..services.calendar_sync import apply_calendar

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.post("/import")
def calendar_import_route(
    payload: CalendarImportRequest | None = None,
    settings: Settings = Depends(get_settings),
) -> dict:
    payload = payload or CalendarImportRequest()
    try:
        result = apply_calendar(settings, payload.ics)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not read calendar: {exc}") from exc
    return result
