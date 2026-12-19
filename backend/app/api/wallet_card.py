"""GET /api/card — local emergency wallet card data from the vault."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import Settings, get_settings
from ..services.wallet_card import build_wallet_card

router = APIRouter(tags=["card"])


@router.get("/card")
def card_route(settings: Settings = Depends(get_settings)) -> dict:
    return build_wallet_card(settings)
