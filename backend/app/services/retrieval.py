import asyncio
import json
import math
import re
from dataclasses import dataclass
from uuid import UUID

from qdrant_client.models import ScoredPoint

from app.core.config import Settings
from app.repositories.documents import DocumentRepository, ReadyDocument
from app.repositories.vectors import VectorRepository
from app.schemas.rag import Candidate, RetrievalTrace, SearchOptions, Source
from app.services.admission import AdmissionGuard
from app.services.ingestion import index_revision

CONTEXT_BYTES = 12_000


@dataclass(frozen=True)
class ContextChunk:
    source: Source
    document: ReadyDocument
    section: str | None
    document_start: int | None = None

    def prompt_data(self) -> dict:
        return {
            "chunk_id": str(self.source.chunk_id), "title": self.source.title, "text": self.source.text,
            "section": self.section, "clause": self.source.clause, "scope": self.document.source_scope,
            "version": self.source.version, "temporal_status": self.source.temporal_status,
            "checked_at": self.document.temporal_checked_at, "valid_from": self.document.valid_from,
            "valid_until": self.document.valid_until,
        }


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _source(point: ScoredPoint, row: ReadyDocument, score: float) -> ContextChunk:
    payload = point.payload or {}
    url = row.source_url or f"/api/v1/documents/{row.id}/file"
    source = Source(
        chunk_id=UUID(str(point.id)), document_id=UUID(row.id), title=row.title, url=url,
        page_start=payload.get("page_start"), page_end=payload.get("page_end"),
        clause=payload.get("clause"), text=payload["text"], score=score,
        temporal_status=row.temporal_status, version=row.version,
    )
    return ContextChunk(source, row, payload.get("section"), payload.get("document_char_start"))


def select_context(search_query: str, options: SearchOptions, points: list[ScoredPoint],
                   active: dict[tuple[str, str], ReadyDocument], *, budget: int = CONTEXT_BYTES
                   ) -> tuple[RetrievalTrace, list[ContextChunk]]:
    candidates: list[Candidate] = []
    context: list[ContextChunk] = []
    seen: list[tuple[ReadyDocument, str]] = []
    used_bytes = 2  # brackets around the selected context array
    for point in sorted(points, key=lambda item: (-item.score, str(item.id))):
        payload = point.payload or {}
        row = active.get((payload.get("document_id"), payload.get("index_revision")))
        if row is None:
            continue
        if not math.isfinite(point.score):
            raise RuntimeError("Non-finite Qdrant score")
        # Cosine uses float32 internally and can exceed 1 by rounding.
        score = max(-1.0, min(1.0, point.score))
        chunk = _source(point, row, score)
        normalized = _normalize(chunk.source.text)
        size = len(json.dumps(chunk.prompt_data(), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        size += int(bool(context))
        if score < options.threshold:
            reason = "below_threshold"
        elif any(
            (row.source_scope, row.version, row.temporal_status, row.valid_from, row.valid_until)
            == (old.source_scope, old.version, old.temporal_status, old.valid_from, old.valid_until)
            and (normalized == text or (row.id == old.id and normalized in text))
            for old, text in seen
        ):
            reason = "duplicate"
        elif len(context) >= options.context_top_k:
            reason = "context_limit"
        elif used_bytes + size > budget:
            reason = "budget_limit"
        else:
            reason = "selected"
            seen.append((row, normalized))
            context.append(chunk)
            used_bytes += size
        candidates.append(Candidate(chunk_id=chunk.source.chunk_id, document_id=chunk.source.document_id,
                                    score=score, selected=reason == "selected", reason=reason,
                                    rank=len(candidates) + 1))
        if len(candidates) == options.candidate_top_k:
            break
    trace = RetrievalTrace(search_query=search_query, **options.model_dump(), candidates=candidates,
                           selected_chunk_ids=[item.source.chunk_id for item in context],
                           selected_context=[item.source for item in context])
    return trace, context


class Retrieval:
    def __init__(self, settings: Settings, documents: DocumentRepository,
                 vectors: VectorRepository, guard: AdmissionGuard):
        self.settings = settings
        self.documents = documents
        self.vectors = vectors
        self.guard = guard

    def _active(self) -> dict[tuple[str, str], ReadyDocument]:
        rows = self.documents.ready_corpus()
        if not rows:
            return {}
        approved = self.guard.approvals()
        return {
            (row.id, row.index_revision): row for row in rows if row.source_id in approved
            and row.source_scope == approved[row.source_id].source_scope
            and row.index_revision == index_revision(approved[row.source_id], self.settings)
            and (row.source_url or row.share_original)
        }

    async def active(self) -> dict[tuple[str, str], ReadyDocument]:
        return await asyncio.to_thread(self._active)

    async def search(self, search_query: str, vector: list[float], options: SearchOptions,
                     active: dict[tuple[str, str], ReadyDocument], *,
                     budget: int = CONTEXT_BYTES) -> tuple[RetrievalTrace, list[ContextChunk]]:
        points = await self.vectors.search(vector, tuple(active), limit=options.candidate_top_k)
        return select_context(search_query, options, points, active, budget=budget)
