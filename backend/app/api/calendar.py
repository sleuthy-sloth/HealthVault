"""Calendar endpoints: ICS import (offline fallback) + optional CalDAV import."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from ..config import Settings, get_settings
from ..models.schemas import CalendarImportRequest
from ..services.caldav_sync import CalDavError, CalDavNotConfigured, sync_caldav
from ..services.calendar_sync import apply_calendar, build_visits_ics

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


@router.post("/caldav/import")
def calendar_caldav_import_route(settings: Settings = Depends(get_settings)) -> dict:
    """Read-only CalDAV fetch using the app password configured in .env."""
    try:
        return sync_caldav(settings)
    except CalDavNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CalDavError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/export/visits.ics")
def calendar_export_visits_route(settings: Settings = Depends(get_settings)) -> Response:
    """Read-only, local all-day ICS export of provider last/next visit dates."""
    ics, count = build_visits_ics(settings)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="healthvault-visits.ics"',
            "X-HealthVault-Visit-Events": str(count),
            "Cache-Control": "no-store",
        },
    )
