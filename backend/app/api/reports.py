"""Providers + Provider Update Reports endpoints."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.responses import FileResponse

from ..config import Settings, get_settings
from ..services import report_generator as rg
from ..services.vault import REPORTS_DIR, read_note
from .deps import get_llm

router = APIRouter(tags=["reports"])


@router.get("/providers")
def providers_route(settings: Settings = Depends(get_settings)) -> dict:
    return {"providers": rg.list_providers(settings.vault)}


@router.post("/reports/generate/{provider_id}")
def generate_report_route(provider_id: str = PathParam(..., max_length=200), settings: Settings = Depends(get_settings)) -> dict:
    if rg.find_provider(settings.vault, provider_id) is None:
        raise HTTPException(status_code=404, detail=f"Provider not found: {provider_id}")
    try:
        return rg.generate_report(settings, provider_id, llm=get_llm(settings))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reports")
def reports_route(settings: Settings = Depends(get_settings)) -> dict:
    return {"reports": rg.list_reports(settings.vault)}


def _report_path(settings: Settings, raw: str) -> Path:
    rel = unquote(raw or "").strip()
    if not rel:
        raise HTTPException(status_code=400, detail="Report path is required")
    vault = settings.vault.resolve()
    path = (vault / rel).resolve()
    reports_root = (vault / REPORTS_DIR).resolve()
    if reports_root not in path.parents and path != reports_root:
        raise HTTPException(status_code=400, detail="Report path must be inside 06_Reports/")
    if path.suffix.lower() not in {".md", ".pdf"}:
        raise HTTPException(status_code=400, detail="Only .md and .pdf reports can be read")
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail=f"Report not found: {rel}")
    return path


@router.get("/reports/content")
def report_content_route(
    path: str = Query(..., max_length=1024, description="Vault-relative path inside 06_Reports/"),
    settings: Settings = Depends(get_settings),
) -> dict:
    target = _report_path(settings, path)
    if target.suffix.lower() == ".pdf":
        raise HTTPException(status_code=400, detail="Use /api/reports/pdf for PDF files")
    meta, body = read_note(target)
    pdf = target.with_suffix(".pdf")
    return {
        "path": str(target.relative_to(settings.vault.resolve())).replace("\\", "/"),
        "meta": meta,
        "markdown": body,
        "pdf_path": (
            str(pdf.relative_to(settings.vault.resolve())).replace("\\", "/") if pdf.exists() else None
        ),
    }


@router.get("/reports/pdf")
def report_pdf_route(
    path: str = Query(..., max_length=1024, description="Vault-relative path inside 06_Reports/"),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    target = _report_path(settings, path)
    if target.suffix.lower() != ".pdf":
        target = target.with_suffix(".pdf")
        if not target.exists():
            raise HTTPException(status_code=404, detail="PDF not generated for this report")
    return FileResponse(str(target), media_type="application/pdf", filename=target.name)
