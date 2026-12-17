from __future__ import annotations

from pydantic import BaseModel, Field


class TextIngestRequest(BaseModel):
    text: str = Field(min_length=1)
    note: str | None = None


class ResearchSource(BaseModel):
    url: str
    title: str | None = None


class ResearchIngestRequest(BaseModel):
    urls: list[str] = Field(default_factory=list)
    sources: list[ResearchSource] = Field(default_factory=list)
    source: str = "manual"


class GraphRebuildRequest(BaseModel):
    threshold: float = 0.6
    max_semantic: int = 25


class CalendarImportRequest(BaseModel):
    ics: str | None = None
