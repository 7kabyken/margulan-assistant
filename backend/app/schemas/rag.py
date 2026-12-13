from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


BoundedText = Annotated[str, StringConstraints(min_length=1, max_length=2_000)]
Score = Annotated[float, Field(ge=-1, le=1)]
AnalysisStatus = Literal["sufficient", "partial", "insufficient", "needs_clarification", "conflicting"]
AnswerStatus = Literal["answered", "partial_answer", "clarification_required", "insufficient_context", "conflicting_sources"]


class HistoryMessage(StrictModel):
    role: Literal["user", "assistant"]
    content: BoundedText


class ChatRequest(StrictModel):
    question: BoundedText
    history: list[HistoryMessage] = Field(default_factory=list, max_length=8)
    language: Literal["auto", "ru", "kk"] = "auto"
    include_debug: bool = False


class SearchOptions(StrictModel):
    candidate_top_k: int = Field(default=10, ge=1, le=50)
    context_top_k: int = Field(default=5, ge=1, le=20)
    threshold: Score = 0.65

    def model_post_init(self, __context) -> None:
        if self.context_top_k > self.candidate_top_k:
            raise ValueError("context_top_k cannot exceed candidate_top_k")


class Source(StrictModel):
    chunk_id: UUID
    document_id: UUID
    title: str
    url: str
    page_start: int | None
    page_end: int | None
    clause: str | None
    text: str
    score: Score | None
    temporal_status: Literal["unknown", "verified_current", "archived"]
    version: str | None


class Evidence(StrictModel):
    id: UUID
    chunk_id: UUID
    quote: str
    char_start: int
    char_end: int


class Claim(StrictModel):
    id: UUID
    text: str
    evidence_ids: list[UUID] = Field(min_length=1)


class ActionStep(StrictModel):
    id: UUID
    order: int
    title: str
    description: str
    deadline: str | None
    department: str | None
    required_documents: list[str]
    conditions: list[str]
    evidence_ids: list[UUID] = Field(min_length=1)


class Candidate(StrictModel):
    chunk_id: UUID
    document_id: UUID
    score: Score
    selected: bool
    reason: Literal["selected", "below_threshold", "duplicate", "context_limit", "budget_limit"]
    rank: int


class RetrievalTrace(StrictModel):
    search_query: str
    candidate_top_k: int
    context_top_k: int
    threshold: Score
    candidates: list[Candidate]
    selected_chunk_ids: list[UUID]
    selected_context: list[Source]


class DebugTrace(StrictModel):
    retrieval: RetrievalTrace | None
    analysis_status: AnalysisStatus | None
    citation_checks_passed: bool | None
    semantic_check: Literal["not_run", "passed", "failed"]
    timings_ms: dict[str, float]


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
