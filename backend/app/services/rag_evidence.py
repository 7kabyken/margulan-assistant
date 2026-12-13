import re
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import Field, StringConstraints

from app.schemas.rag import AnalysisStatus, Claim, Evidence, StrictModel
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


class DraftClaim(StrictModel):
    text: Short
    evidence: list[EvidenceNumber] = Field(min_length=1, max_length=6)


class Draft(StrictModel):
    claims: list[DraftClaim] = Field(min_length=1, max_length=8)


class SemanticReview(StrictModel):
    verdict: Literal["supported", "unsupported"]
    coverage: Literal["complete", "partial"]


class InvalidEvidence(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedFact:
    label: int
    text: str
    evidence: Evidence
    chunk: ContextChunk

    def prompt_data(self) -> dict:
        return {"evidence": self.label, "fact": self.text, "quote": self.evidence.quote,
                "chunk_id": str(self.evidence.chunk_id), "scope": self.chunk.document.source_scope,
                "temporal_status": self.chunk.source.temporal_status}


def verify_quotes(analysis: Interpretation, context: list[ContextChunk],
                  request_id: UUID) -> dict[int, VerifiedFact]:
    by_id = {str(chunk.source.chunk_id): chunk for chunk in context}
    facts = {}
    for label, fact in enumerate(analysis.facts, 1):
        chunk = by_id.get(fact.chunk_id)
        if chunk is None or not fact.quote.strip() or not fact.text.strip() or INJECTION.search(fact.quote):
            raise InvalidEvidence("invalid_quote_reference")
        start = chunk.source.text.find(fact.quote)
        if start < 0:
            raise InvalidEvidence("quote_not_in_chunk")
        end = start + len(fact.quote)
        evidence = Evidence(id=uuid5(request_id, f"{fact.chunk_id}:{start}:{end}"),
                            chunk_id=chunk.source.chunk_id, quote=chunk.source.text[start:end],
                            char_start=start, char_end=end)
        facts[label] = VerifiedFact(label, fact.text, evidence, chunk)
    if analysis.status in ("sufficient", "partial", "conflicting") and not facts:
        raise InvalidEvidence("no_cited_facts")
    if analysis.status == "conflicting" and len({fact.chunk.source.document_id for fact in facts.values()}) < 2:
        raise InvalidEvidence("conflict_requires_two_sources")
    return facts


def _numbers(text: str) -> set[str]:
    compact = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)
    return {value.replace(",", ".") for value in _NUMBER.findall(compact)}


def verify_claims(draft: Draft, facts: dict[int, VerifiedFact], request_id: UUID
                  ) -> tuple[list[Claim], list[VerifiedFact]]:
    claims = []
    used = {}
    for index, claim in enumerate(draft.claims):
        if any(label not in facts for label in claim.evidence):
            raise InvalidEvidence("unknown_evidence")
        refs = [facts[label] for label in dict.fromkeys(claim.evidence)]
        numbers = set().union(*(_numbers(ref.evidence.quote) for ref in refs))
        text = claim.text.strip()
        if (not text or INJECTION.search(text) or _URL.search(text) or not _numbers(text) <= numbers
                or (_ASSERT_CURRENT.search(text) and any(ref.chunk.source.temporal_status == "unknown" for ref in refs))):
            raise InvalidEvidence("invalid_claim")
        claims.append(Claim(id=uuid5(request_id, f"claim:{index}"), text=text,
                            evidence_ids=list(dict.fromkeys(ref.evidence.id for ref in refs))))
        used.update((ref.label, ref) for ref in refs)
    return claims, list(used.values())
