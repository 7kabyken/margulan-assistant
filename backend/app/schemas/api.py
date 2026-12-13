from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import AnyHttpUrl, AwareDatetime, ConfigDict, NonNegativeInt, StringConstraints, WithJsonSchema

from app.schemas.rag import BoundedText, NonEmptyText, PositiveInteger, RetrievalTrace, SearchOptions, StrictModel, Timings

Category = Literal["academic", "procedures", "financial", "campus_life", "mobility", "contacts", "other"]
Language = Literal["ru", "kk", "en", "mixed", "unknown"]
TemporalStatus = Literal["unknown", "verified_current", "archived"]
DocumentFormat = Literal["pdf", "txt", "md", "html"]
SourceUrl = Annotated[AnyHttpUrl, WithJsonSchema({"type": "string", "format": "uri"})]


class Error(StrictModel):
    request_id: UUID
    code: NonEmptyText
    message: NonEmptyText
    retryable: bool


class Document(StrictModel):
    id: UUID
    title: NonEmptyText
    format: DocumentFormat
    category: Category
    language: Language
    source_url: SourceUrl | None
    share_original: bool
    version: str | None
    valid_from: date | None
    valid_until: date | None
    temporal_status: TemporalStatus
    temporal_checked_at: datetime | None
    status: Literal["uploaded", "processing", "embedding", "indexing", "ready", "failed", "deleting"]
    size_bytes: PositiveInteger
    page_count: PositiveInteger | None
    chunk_count: NonNegativeInt
    summary: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row):
        values = {field: row[field] for field in cls.model_fields}
        values["share_original"] = bool(values["share_original"])
        return cls.model_validate(values, strict=False)


class DocumentList(StrictModel):
    items: list[Document]
    total: NonNegativeInt


class Upload(StrictModel):
    model_config = ConfigDict(strict=False)

    file: UploadFile
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    category: Category
    source_url: SourceUrl = None
    processing_authorized: Literal[True]
    share_original: bool = False
    language: Language = None
    version: str = None
    valid_from: date = None
    valid_until: date = None
    temporal_status: TemporalStatus = None
    temporal_checked_at: AwareDatetime = None


class SearchRequest(SearchOptions):
    query: BoundedText


class SearchResponse(StrictModel):
    request_id: UUID
    retrieval: RetrievalTrace
    timings_ms: Timings
