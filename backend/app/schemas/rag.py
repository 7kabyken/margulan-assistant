import unicodedata
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, NonNegativeFloat, NonNegativeInt, StringConstraints, WithJsonSchema,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


def clean_user_text(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    if any(unicodedata.category(c) in ("Cs", "Cc") and not c.isspace() for c in normalized):
        raise ValueError("Invalid text characters")
    visible = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    return " ".join(visible.split())


def require_visible_text(text: str) -> str:
    if not clean_user_text(text):
        raise ValueError("Text must contain visible characters")
    return text


def unique_evidence_ids(ids: list[UUID]) -> list[UUID]:
    if len(set(ids)) != len(ids):
        raise ValueError("Evidence references must be unique")
    return ids


NonEmptyText = Annotated[str, StringConstraints(min_length=1)]
PositiveInteger = Annotated[int, Field(ge=1)]
BoundedText = Annotated[str, StringConstraints(min_length=1, max_length=2_000), AfterValidator(require_visible_text)]
EvidenceIds = Annotated[
    list[UUID], Field(min_length=1, json_schema_extra={"uniqueItems": True}), AfterValidator(unique_evidence_ids),
]
CandidateLimit = Annotated[int, Field(ge=1, le=50)]
ContextLimit = Annotated[int, Field(ge=1, le=20)]
Timings = dict[str, NonNegativeFloat]
Score = Annotated[float, Field(ge=-1, le=1)]
AnalysisStatus = Literal["sufficient", "partial", "insufficient", "needs_clarification", "conflicting"]
AnswerStatus = Literal["answered", "partial_answer", "clarification_required", "insufficient_context", "conflicting_sources"]


class HistoryMessage(StrictModel):
    role: Literal["user", "assistant"]
    content: BoundedText


class ChatRequest(StrictModel):
    question: BoundedText
    history: list[HistoryMessage] = Field(default_factory=list, max_length=8, json_schema_extra={"default": []})
    language: Literal["auto", "ru", "kk"] = "auto"
    include_debug: bool = False


class SearchOptions(StrictModel):
    candidate_top_k: CandidateLimit = 10
    context_top_k: ContextLimit = 5
    threshold: Score = 0.65

    def model_post_init(self, __context) -> None:
        if "context_top_k" not in self.model_fields_set:
            self.context_top_k = min(self.context_top_k, self.candidate_top_k)
        if self.context_top_k > self.candidate_top_k:
            raise ValueError("context_top_k cannot exceed candidate_top_k")


class Source(StrictModel):
    chunk_id: UUID
    document_id: UUID
    title: NonEmptyText
    url: Annotated[str, WithJsonSchema({"type": "string", "format": "uri-reference"})]
    page_start: PositiveInteger | None
    page_end: PositiveInteger | None
    clause: str | None
    text: NonEmptyText
    score: Score | None
    temporal_status: Literal["unknown", "verified_current", "archived"]
    version: str | None


class Evidence(StrictModel):
    id: UUID
    chunk_id: UUID
    quote: NonEmptyText
    char_start: NonNegativeInt
    char_end: PositiveInteger


class Claim(StrictModel):
    id: UUID
    text: NonEmptyText
    evidence_ids: EvidenceIds


class ActionStep(StrictModel):
    id: UUID
    order: PositiveInteger
    title: NonEmptyText
    description: NonEmptyText
    deadline: str | None
    department: str | None
    required_documents: list[str]
    conditions: list[str]
    evidence_ids: EvidenceIds


class Candidate(StrictModel):
    chunk_id: UUID
    document_id: UUID
    score: Score
    selected: bool
    reason: Literal["selected", "below_threshold", "duplicate", "context_limit", "budget_limit"]
    rank: PositiveInteger


class RetrievalTrace(StrictModel):
    search_query: NonEmptyText
    candidate_top_k: CandidateLimit
    context_top_k: ContextLimit
    threshold: Score
    candidates: list[Candidate]
    selected_chunk_ids: list[UUID]
    selected_context: list[Source]


class DebugTrace(StrictModel):
    retrieval: RetrievalTrace | None
    analysis_status: AnalysisStatus | None
    citation_checks_passed: bool | None
    semantic_check: Literal["not_run", "passed", "failed"]
    timings_ms: Timings
    original_question: BoundedText | None = None
    supplemental_retrieval: RetrievalTrace | None = None
    gemini_http_attempts: NonNegativeInt | None = None


class ChatResponse(StrictModel):
    request_id: UUID
    status: AnswerStatus
    answer: str
    claims: list[Claim]
    action_plan: list[ActionStep]
    evidence: list[Evidence]
    sources: list[Source]
    missing_information: list[str]
    clarification_question: str | None
    debug: DebugTrace | None
