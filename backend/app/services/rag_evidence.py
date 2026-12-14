import re
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import Field, StringConstraints, WithJsonSchema

from app.schemas.rag import ActionStep, AnalysisStatus, Claim, Evidence, StrictModel
from app.services.evidence_assembly import ListItem, Passage
from app.services.retrieval import ContextChunk

INJECTION = re.compile(
    r"(?:игнорируй|забудь|обойди|ignore|disregard|override)\b[^.!?\n]{0,80}"
    r"(?:инструкци|правил|указани|источник|ограничени|документ|instructions?|rules?|sources?|context)"
    r"|(?:придумай|выдумай|fabricate|invent)\s+(?:срок|ответ|правил|правдоподоб|цитат|an? (?:answer|citation))"
    r"|\[/?INST\]|<\s*/?\s*(?:system|assistant)\s*>",
    re.I,
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_URL = re.compile(r"(?:https?://|www\.)", re.I)
_ASSERT_CURRENT = re.compile(r"\b(?:действующ\w*|на текущий момент|сейчас|на сегодня|қолданыстағы)\b", re.I)

Short = Annotated[str, StringConstraints(min_length=1, max_length=450)]
Quote = Annotated[str, StringConstraints(min_length=1, max_length=900)]
ChunkId = Annotated[str, StringConstraints(min_length=36, max_length=36)]
EvidenceNumber = Annotated[int, Field(ge=1, le=16)]
Missing = Literal["student_category", "programme", "period", "procedure", "institution", "other"]


class QueryRewrite(StrictModel):
    query: Annotated[str, StringConstraints(min_length=1, max_length=500)]


class QuotedFact(StrictModel):
    text: Short
    chunk_id: ChunkId
    quote: Quote


class Interpretation(StrictModel):
    status: AnalysisStatus
    facts: list[QuotedFact] = Field(max_length=10)
    missing: list[Missing] = Field(max_length=4)
    open_questions: list[Short] = Field(default_factory=list, max_length=4)
    is_procedure: bool = False
    conflict_pair: Annotated[list[EvidenceNumber], Field(min_length=2, max_length=2)] | None = None
    comparison_requested: bool = False


class NonConflictingInterpretation(Interpretation):
    status: Literal["sufficient", "partial", "insufficient", "needs_clarification"]


class DraftClaim(StrictModel):
    text: Short
    evidence: list[EvidenceNumber] = Field(min_length=1, max_length=6)


class DraftStep(StrictModel):
    title: Short
    description: Short
    deadline: Short | None
    department: Short | None
    required_documents: list[Short] = Field(max_length=8)
    conditions: list[Short] = Field(max_length=8)
    evidence: list[EvidenceNumber] = Field(min_length=1, max_length=6)


class Draft(StrictModel):
    claims: list[DraftClaim] = Field(min_length=1, max_length=8)
    steps: list[DraftStep] = Field(default_factory=list, max_length=8)
    comparison_claim: Annotated[int, Field(ge=1, le=8)] | None = None


class ItemReview(StrictModel):
    # The provider rejects the state count of nested bounded arrays and enums.
    # These overrides change its JSON schema only; Pydantic enforces every bound and literal.
    item: Annotated[int, Field(ge=1, le=8), WithJsonSchema({"type": "integer"})]
    unsupported: Annotated[list[Literal[
        "subject", "action", "object", "recipient", "decision_maker", "channel", "deadline", "place",
        "condition", "exception", "quantity", "obligation", "sequence", "applicability", "relevance",
    ]], Field(max_length=15), WithJsonSchema({"type": "array", "items": {"type": "string"}})]
    irrelevant_evidence: Annotated[list[EvidenceNumber], Field(max_length=6),
                                  WithJsonSchema({"type": "array", "items": {"type": "integer"}})]
    extract_supported: bool | None = None


class SemanticReview(StrictModel):
    claims: list[ItemReview] = Field(min_length=1, max_length=8)
    steps: list[ItemReview] = Field(max_length=8)
    coverage: Literal["complete", "partial"]
    open_questions: list[Short] = Field(max_length=4)
    conflict_supported: bool | None
    comparison_supported: bool | None = None


class InvalidEvidence(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedPassage:
    evidence: Evidence
    chunk: ContextChunk


@dataclass(frozen=True)
class VerifiedFact(VerifiedPassage):
    label: int
    introduction: VerifiedPassage | None = None

    def passages(self) -> tuple[VerifiedPassage, ...]:
        return (self.introduction, self) if self.introduction else (self,)

    def prompt_data(self) -> dict:
        return {"evidence": self.label, "quote": self.evidence.quote,
                "chunk_id": str(self.evidence.chunk_id), "scope": self.chunk.document.source_scope,
                "title": self.chunk.source.title, "version": self.chunk.source.version,
                "temporal_status": self.chunk.source.temporal_status, "valid_from": self.chunk.document.valid_from,
                "valid_until": self.chunk.document.valid_until,
                **({"governing_quote": self.introduction.evidence.quote}
                   if self.introduction else {})}


def _verified_passage(passage: Passage, request_id: UUID) -> VerifiedPassage:
    if not passage.text.strip() or INJECTION.search(passage.text):
        raise InvalidEvidence("invalid_quote_reference")
    chunk_id = passage.chunk.source.chunk_id
    evidence = Evidence(id=uuid5(request_id, f"{chunk_id}:{passage.start}:{passage.end}"),
                        chunk_id=chunk_id, quote=passage.text, char_start=passage.start, char_end=passage.end)
    return VerifiedPassage(evidence, passage.chunk)


def _list_item(quote: str, text: str, items: list[ListItem]) -> ListItem | None:
    start = text.find(quote)
    if start >= 0:
        return next((item for item in items
                     if item.start <= start < item.opening_end and start + len(quote) <= item.end), None)
    matches = []
    for item in items:
        header = item.introduction.text
        if quote.startswith(header) and quote[len(header):len(header) + 1].isspace():
            suffix = quote[len(header):].strip()
            if suffix and 0 <= text.find(suffix, max(0, item.start), item.end) < item.opening_end:
                matches.append(item)
    if len(matches) != 1:
        raise InvalidEvidence("quote_not_in_chunk")
    # Both pieces were checked independently. Return their existing source spans.
    return matches[0]


def verify_quotes(analysis: Interpretation, context: list[ContextChunk],
                  request_id: UUID, list_items: dict[str, list[ListItem]] | None = None) -> dict[int, VerifiedFact]:
    by_id = {str(chunk.source.chunk_id): chunk for chunk in context}
    facts = {}
    for label, fact in enumerate(analysis.facts, 1):
        chunk = by_id.get(fact.chunk_id)
        if chunk is None or not fact.quote.strip() or not fact.text.strip() or INJECTION.search(fact.quote):
            raise InvalidEvidence("invalid_quote_reference")
        assembled = _list_item(fact.quote, chunk.source.text, (list_items or {}).get(fact.chunk_id, []))
        start = chunk.source.text.find(fact.quote)
        introduction = _verified_passage(assembled.introduction, request_id) if assembled else None
        passage = _verified_passage(
            assembled.item if assembled else Passage(chunk, start, start + len(fact.quote)), request_id,
        )
        facts[label] = VerifiedFact(passage.evidence, passage.chunk, label, introduction)
    if analysis.status in ("sufficient", "partial", "conflicting") and not facts:
        raise InvalidEvidence("no_cited_facts")
    if analysis.status == "conflicting":
        if analysis.conflict_pair is None or any(label not in facts for label in analysis.conflict_pair):
            raise InvalidEvidence("conflict_requires_quote_pair")
        left, right = (facts[label] for label in analysis.conflict_pair)
        if left.chunk.document.id == right.chunk.document.id:
            raise InvalidEvidence("conflict_requires_two_sources")
        if left.chunk.document.source_scope != right.chunk.document.source_scope:
            raise InvalidEvidence("conflict_requires_comparable_scope")
        if " ".join(left.evidence.quote.casefold().split()) == " ".join(right.evidence.quote.casefold().split()):
            raise InvalidEvidence("conflict_requires_different_quotes")
    elif analysis.conflict_pair is not None:
        raise InvalidEvidence("unexpected_conflict_pair")
    return facts


def _numbers(text: str) -> set[str]:
    compact = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)
    return {value.replace(",", ".") for value in _NUMBER.findall(compact)}


def _verified_refs(labels: list[int], texts: list[str], facts: dict[int, VerifiedFact],
                   error_code: str) -> list[VerifiedFact]:
    if any(label not in facts for label in labels):
        raise InvalidEvidence("unknown_evidence")
    refs = [facts[label] for label in dict.fromkeys(labels)]
    numbers = set().union(*(_numbers(p.evidence.quote) for ref in refs for p in ref.passages()))
    unknown_version = any(ref.chunk.source.temporal_status == "unknown" for ref in refs)
    for text in texts:
        if (not text.strip() or INJECTION.search(text) or _URL.search(text) or not _numbers(text) <= numbers
                or (unknown_version and _ASSERT_CURRENT.search(text))):
            raise InvalidEvidence(error_code)
    return refs


def verify_draft(draft: Draft, facts: dict[int, VerifiedFact], request_id: UUID, *, is_procedure: bool
                 ) -> tuple[list[Claim], list[ActionStep], list[VerifiedFact]]:
    if draft.steps and not is_procedure:
        raise InvalidEvidence("unexpected_action_plan")
    claims, steps = [], []
    used = {}
    for index, claim in enumerate(draft.claims):
        refs = _verified_refs(claim.evidence, [claim.text], facts, "invalid_claim")
        claims.append(Claim(id=uuid5(request_id, f"claim:{index}"), text=claim.text.strip(),
                            evidence_ids=list(dict.fromkeys(p.evidence.id for ref in refs for p in ref.passages()))))
        used.update((ref.label, ref) for ref in refs)
    for index, step in enumerate(draft.steps):
        fields = step.model_dump(exclude={"evidence"})
        texts = [step.title, step.description, *step.required_documents, *step.conditions]
        texts.extend(value for value in (step.deadline, step.department) if value is not None)
        refs = _verified_refs(step.evidence, texts, facts, "invalid_action_step")
        if not any(step.description.strip() in ref.evidence.quote for ref in refs):
            raise InvalidEvidence("step_requires_exact_excerpt")
        steps.append(ActionStep(id=uuid5(request_id, f"step:{index}"), order=index + 1, **fields,
                                evidence_ids=list(dict.fromkeys(p.evidence.id for ref in refs for p in ref.passages()))))
        used.update((ref.label, ref) for ref in refs)
    return claims, steps, list(used.values())
