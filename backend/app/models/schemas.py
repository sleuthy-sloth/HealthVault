"""Request schemas with hard size limits (input hardening).

Every free-text field is capped so a single request cannot exhaust memory
or disk on the Hub. Caps are generous for legitimate personal use.
"""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Caps (characters unless noted).
MAX_TEXT_CHARS = 20_000
MAX_NOTE_CHARS = 5_000
MAX_URL_CHARS = 2_048
MAX_URLS = 50
MAX_TITLE_CHARS = 500
MAX_SOURCE_CHARS = 100
MAX_ICS_CHARS = 2_000_000  # ~2 MB of ICS text
MAX_CLINICAL_TERMS = 20
MAX_TERM_CHARS = 80
MAX_SEMANTIC_EDGES = 200
MAX_TOKEN_CHARS = 512
MAX_MED_ID_CHARS = 100

UrlStr = Annotated[str, Field(max_length=MAX_URL_CHARS)]
TermStr = Annotated[str, Field(min_length=1, max_length=MAX_TERM_CHARS)]


class TextIngestRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)


class ResearchSource(BaseModel):
    url: UrlStr
    title: str | None = Field(default=None, max_length=MAX_TITLE_CHARS)


class ResearchIngestRequest(BaseModel):
    urls: list[UrlStr] = Field(default_factory=list, max_length=MAX_URLS)
    sources: list[ResearchSource] = Field(default_factory=list, max_length=MAX_URLS)
    source: str = Field(default="manual", max_length=MAX_SOURCE_CHARS)


class GraphRebuildRequest(BaseModel):
    threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    max_semantic: int = Field(default=25, ge=0, le=MAX_SEMANTIC_EDGES)


class CalendarImportRequest(BaseModel):
    ics: str | None = Field(default=None, max_length=MAX_ICS_CHARS)


class SessionSignInRequest(BaseModel):
    """POST /api/auth/session body: the Hub token, exchanged for a cookie."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=MAX_TOKEN_CHARS)


class ReportGenerateRequest(BaseModel):
    """POST /api/reports/generate/{provider_id} body.

    Per-report toggle: embed linked photos as base64 data URIs in the
    offline HTML and PDF. Default true; the Markdown always keeps its links.
    """

    model_config = ConfigDict(extra="forbid")

    embed_images: bool = True


class NotePatchRequest(BaseModel):
    """PATCH /api/notes/{note_id} body.

    Both fields are optional; omitted means "leave unchanged", while an
    explicit ``"severity": null`` clears the severity. The route uses
    ``model_fields_set`` to tell the two apart.
    """

    model_config = ConfigDict(extra="forbid")

    severity: int | None = Field(default=None, ge=1, le=10)
    clinical_terms: list[TermStr] | None = Field(
        default=None, max_length=MAX_CLINICAL_TERMS
    )


class AdherenceCheckinRequest(BaseModel):
    """POST /api/adherence/checkin body.

    ``status`` records that dose day as taken or skipped; ``null`` clears
    the check-in (tap the active choice again to undo). ``date`` defaults
    to today on the Hub.
    """

    model_config = ConfigDict(extra="forbid")

    med_id: str = Field(min_length=1, max_length=MAX_MED_ID_CHARS)
    status: str | None = Field(default=None, pattern="^(taken|skipped)$")
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
