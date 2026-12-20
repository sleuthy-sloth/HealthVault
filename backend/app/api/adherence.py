"""GET /api/adherence, POST /api/adherence/checkin — local dose tracking."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ..config import Settings, get_settings
from ..models.schemas import AdherenceCheckinRequest
from ..services.adherence import build_adherence, record_checkin

router = APIRouter(tags=["adherence"])


@router.get("/adherence")
def adherence_route(
    period: str = Query(default="week", description="Calendar strip range: week or month"),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        return build_adherence(settings, period=period)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/adherence/checkin")
def adherence_checkin_route(
    payload: AdherenceCheckinRequest,
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        return record_checkin(
            settings,
            payload.med_id,
            payload.status,
            date_str=payload.date,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
