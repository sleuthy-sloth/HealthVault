"""PATCH /api/notes/{note_id} — edit severity / clinical terms in place.

Contract (frontend relies on this shape):

- Body: ``{"severity": int|null (optional), "clinical_terms": [str]
  (optional)}``. Omitted fields are left unchanged; explicit
  ``"severity": null`` clears the severity.
- Severity must be 1-10 or null (schema-validated, 422 otherwise).
- Clinical terms are filtered through the terminology allowlist
  (including any extra rows in the vault's ``_system/clinical_terms.md``);
  non-allowlisted terms are dropped and reported, never written.
- Frontmatter is updated atomically via the vault writer; the note body
  is preserved.
- Returns ``{"id", "severity", "clinical_terms", "dropped_terms"}`` where
  ``clinical_terms`` is the stored list of ``{"term", "code_hint"}``
  dicts (same shape as every other endpoint) and ``dropped_terms`` is a
  list of the rejected names from this request.
- 404 for an unknown note id. Auth middleware already covers /api/*.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam

from ..config import Settings, get_settings
from ..models.schemas import NotePatchRequest
from ..services import terminology, vault as v

router = APIRouter(prefix="/notes", tags=["notes"])


@router.patch("/{note_id}")
def patch_note_route(
    payload: NotePatchRequest,
    note_id: str = PathParam(..., max_length=200),
    settings: Settings = Depends(get_settings),
) -> dict:
    found = v.find_note_by_id(settings.vault, note_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"Note not found: {note_id}")
    path, meta, _body = found

    updates: dict = {}
    dropped: list[str] = []
    if "severity" in payload.model_fields_set:
        # Schema already enforced 1-10 or null. write_note omits None
        # values from frontmatter, which reads back as null severity.
        updates["severity"] = payload.severity
    if "clinical_terms" in payload.model_fields_set and payload.clinical_terms is not None:
        extra = terminology.load_term_allowlist(
            settings.vault / v.SYSTEM_DIR / "clinical_terms.md"
        )
        accepted, dropped = terminology.filter_clinical_terms(
            payload.clinical_terms, extra_terms=extra
        )
        updates["clinical_terms"] = accepted

    if updates:
        meta = v.update_note(path, updates)

    return {
        "id": str(meta.get("id") or note_id),
        "severity": meta.get("severity"),
        "clinical_terms": meta.get("clinical_terms") or [],
        "dropped_terms": dropped,
    }
