"""GET /api/media?path=... — serve vault photos inside 03_Media/ locally."""
from __future__ import annotations

from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from ..config import Settings, get_settings
from ..services.vault import MEDIA_DIR

router = APIRouter(tags=["media"])

_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".tiff": "image/tiff",
}


@router.get("/media")
def media_route(
    path: str = Query(..., max_length=1024, description="Vault-relative path inside 03_Media/"),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    vault = settings.vault.resolve()
    target = (vault / unquote(path)).resolve()
    media_root = (vault / MEDIA_DIR).resolve()
    if media_root not in target.parents:
        raise HTTPException(status_code=400, detail="Media path must be inside 03_Media/")
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Media not found: {path}")
    media_type = _MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(str(target), media_type=media_type)
