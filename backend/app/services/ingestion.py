import asyncio
import json
import logging
import math
import os
import re
import shutil
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile
from time import monotonic
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from qdrant_client import models

from app.core.config import Settings
from app.repositories.documents import CorpusSource, DocumentRepository, NewDocument
from app.repositories.files import FileStore
from app.repositories.vectors import VectorRepository
from app.services.admission import AdmissionError, AdmissionGuard, AdmittedDocument
from app.services.chunking import Chunk, chunk_document
from app.services.gemini import EMBEDDING_BATCH_SIZE, GeminiAdapter, GeminiError
from app.services.parser import ParseError, ParsedDocument, parse_document

logger = logging.getLogger(__name__)
_PIPELINE_VERSION = "m4-parser-chunker-v1"
_SUMMARY_BYTES = 24_000
_RESTRICTED_CONTENT = re.compile(
    r"\b\d{12}\b|[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}|"
    r"^\s*(?:для служебного пользования|совершенно секретно|секретно)\s*$", re.I | re.M,
)


class IngestionError(RuntimeError):
    pass


class GeminiRequests:
    """Only record operation and status, never headers, request bodies or keys."""

    def __init__(self, interval: float = 0):
        self.interval = interval
        self._last = None
        self.attempts = Counter()
        self.responses = Counter()

    async def request(self, request: httpx.Request) -> None:
        if self._last is not None:
            await asyncio.sleep(max(0, self.interval - (monotonic() - self._last)))
        self._last = monotonic()
        operation = request.url.path.rsplit(":", 1)[-1]
        self.attempts[operation] += 1

    async def response(self, response: httpx.Response) -> None:
        self.responses[str(response.status_code)] += 1

    @property
    def hooks(self):
        return {"request": [self.request], "response": [self.response]}

    def snapshot(self) -> dict:
        return {"http_attempts": dict(self.attempts), "http_statuses": dict(self.responses)}


def _artifact_path(root: Path, document_id: str, revision: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise IngestionError("invalid_revision")
    return root / str(UUID(document_id)) / f"{revision}.json"


def _write_artifact(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, ensure_ascii=False, separators=(",", ":"))
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def index_revision(source: CorpusSource, settings: Settings) -> str:
    values = (
        _PIPELINE_VERSION, source.provenance["sha256"], source.provenance,
        settings.gemini_embedding_model, settings.gemini_embedding_dimensions, settings.gemini_generation_model,
        settings.chunk_size, settings.chunk_max_size, settings.chunk_overlap,
    )
    return sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _point_id(document_id: str, revision: str, index: int) -> str:
    return str(uuid5(UUID(document_id), f"{revision}:{index}"))


def _summary_batches(parsed: ParsedDocument):
    # Preserve section labels when several small sections share one request.
    parts = []
    length = 0
    section = None
    for block in parsed.blocks:
        for offset in range(0, len(block.text), _SUMMARY_BYTES // 5):
            text = block.text[offset:offset + _SUMMARY_BYTES // 5]
            label = (block.section or "")[:500]
            part = f"Раздел: {label}\n{text}" if label and (not parts or section != label) else text
            size = len(part.encode()) + 2
            if length + size > _SUMMARY_BYTES:
                yield "\n\n".join(parts)
                parts = []
                length = 0
                part = f"Раздел: {label}\n{text}" if label else text
                size = len(part.encode()) + 2
            parts.append(part)
            section = label
            length += size
    if parts:
        yield "\n\n".join(parts)


async def _cleanup(documents: DocumentRepository, vectors: VectorRepository, root: Path,
                   document_id: str, revision: str | None) -> None:
    await vectors.delete_document(document_id)
    if revision is not None:
        await asyncio.to_thread(_artifact_path(root, document_id, revision).unlink, missing_ok=True)
    await asyncio.to_thread(documents.finish_cleanup, document_id)


async def recover_ingestion(
    documents: DocumentRepository, vectors: VectorRepository, settings: Settings, guard: AdmissionGuard,
) -> bool:
    try:
        approved = {source_id: index_revision(source, settings)
                    for source_id, source in (await asyncio.to_thread(guard.approvals)).items()}
    except AdmissionError:
        approved = None
    for document_id, revision in await asyncio.to_thread(documents.recover, approved):
        try:
            await _cleanup(documents, vectors, settings.processed_path, document_id, revision)
        except Exception as error:
            logger.warning("Ingestion cleanup deferred (%s)", type(error).__name__)
    return approved is not None or not await asyncio.to_thread(documents.has_managed_documents)


class Ingestion:
    def __init__(self, settings: Settings, documents: DocumentRepository, files: FileStore,
                 vectors: VectorRepository, gemini: GeminiAdapter | None, requests: GeminiRequests | None = None,
                 *, guard: AdmissionGuard | None = None):
        self.settings = settings
        self.documents = documents
        self.files = files
        self.vectors = vectors
        self.gemini = gemini
        self.requests = requests
        self.guard = guard
        self._serial = asyncio.Lock()

    async def ingest(self, admitted: AdmittedDocument) -> dict:
        async with self._serial:
            return await self._ingest(admitted)

    async def _ingest(self, admitted: AdmittedDocument) -> dict:
        started = monotonic()
        existing = await asyncio.to_thread(self.documents.by_hash, admitted.digest)
        revision = index_revision(admitted.source, self.settings)
        if existing is not None and existing["source_id"] != admitted.source.source_id:
            raise IngestionError("duplicate_source_content")
        if existing is not None and existing["index_revision"] == revision and existing["status"] == "ready":
            try:
                stats = await self.verify(admitted)
            except (IngestionError, OSError, json.JSONDecodeError):
                logger.warning("Stored ingestion failed verification; rebuilding the approved revision")
            else:
                return {**stats, "reused": True, "http_attempts": {}, "http_statuses": {},
                        "summarization_calls": 0, "embedding_batches": 0,
                        "elapsed_seconds": round(monotonic() - started, 3)}
        if self.gemini is None:
            raise IngestionError("gemini_not_configured")
        if existing is None:
            key = uuid5(NAMESPACE_URL, f"margulan:original:{admitted.digest}").hex
            saved = await asyncio.to_thread(self.files.save, BytesIO(admitted.content), key=key)
            document_id = await asyncio.to_thread(self.documents.create, admitted.document, saved, source=admitted.source)
        else:
            document_id = existing["id"]
            await asyncio.to_thread(self.files.save, BytesIO(admitted.content), key=existing["storage_key"])

        return await self._process(document_id, admitted, revision, started)

    async def ingest_saved(self, document_id: str, source: CorpusSource, document: NewDocument) -> None:
        async with self._serial:
            row = await asyncio.to_thread(self.documents.get, document_id)

            def read_content() -> bytes:
                with self.files.open(row["storage_key"]) as original:
                    content = original.read(self.files.max_bytes + 1)
                if len(content) != row["size_bytes"] or sha256(content).hexdigest() != source.provenance["sha256"]:
                    raise IngestionError("stored_original_hash_mismatch")
                if self.guard is not None:
                    self.guard.confirm(source)
                return content

            content = await asyncio.to_thread(read_content)
            admitted = AdmittedDocument(source, document, row["sha256"], content)
            await self._process(document_id, admitted, index_revision(source, self.settings), monotonic())

    async def remove_marked(self, document_id: str, storage_key: str) -> None:
        await self.vectors.delete_document(document_id)
        await asyncio.to_thread(self.files.remove, storage_key)
        directory = self.settings.processed_path / str(UUID(document_id))
        try:
            await asyncio.to_thread(shutil.rmtree, directory)
        except FileNotFoundError:
            pass
        await asyncio.to_thread(self.documents.finish_deleting, document_id)

    async def _process(self, document_id: str, admitted: AdmittedDocument, revision: str, started: float) -> dict:
        stats = {"source_id": admitted.source.source_id, "document_id": document_id, "revision": revision,
                 "summarization_calls": 0, "embedding_batches": 0, "vectors": 0, "points": 0, "warnings": []}
        if self.requests is not None:
            self.requests.attempts.clear()
            self.requests.responses.clear()
        await asyncio.to_thread(self.documents.start_ingestion, document_id, revision, admitted.source, admitted.document)
        stopping = False
        try:
            # SQLite has withdrawn any former active revision before changing its points.
            await self.vectors.delete_document(document_id)
            parsed = await asyncio.to_thread(parse_document, admitted.content, admitted.document.format)
            if _RESTRICTED_CONTENT.search(parsed.text):
                raise IngestionError("potentially_restricted_content")
            chunks = await asyncio.to_thread(
                chunk_document, parsed, admitted.document.title, target=self.settings.chunk_size,
                maximum=self.settings.chunk_max_size, overlap=self.settings.chunk_overlap,
            )
            counts = [chunk.token_count for chunk in chunks]
            sizes = [len(chunk.text) for chunk in chunks]
            stats.update(extracted_chars=sum(len(block.original_text) for block in parsed.blocks),
                         chars=len(parsed.text), chunks=len(chunks), min_tokens=min(counts),
                         mean_tokens=round(mean(counts), 2), max_tokens=max(counts),
                         min_chunk_chars=min(sizes), mean_chunk_chars=round(mean(sizes), 2), max_chunk_chars=max(sizes),
                         max_embedding_bytes=max(len(chunk.embedding_text.encode()) for chunk in chunks),
                         dimensions=self.settings.gemini_embedding_dimensions, warnings=parsed.warnings)
            summaries = []
            for part in _summary_batches(parsed):
                if self.guard is not None:
                    await asyncio.to_thread(self.guard.confirm, admitted.source)
                stats["summarization_calls"] += 1
                result = await self.gemini.summarize_text(part)
                summaries.append(result.model_dump())
            await asyncio.to_thread(self.documents.advance, document_id, "embedding")
            embeddings = []
            for start in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
                if self.guard is not None:
                    await asyncio.to_thread(self.guard.confirm, admitted.source)
                batch = chunks[start:start + EMBEDDING_BATCH_SIZE]
                stats["embedding_batches"] += 1
                embeddings.extend(await self.gemini.embed_documents([chunk.embedding_text for chunk in batch]))
                stats["vectors"] = len(embeddings)
            if len(embeddings) != len(chunks):
                raise IngestionError("embedding_count_mismatch")
            await asyncio.to_thread(self.documents.advance, document_id, "indexing")
            for start in range(0, len(chunks), 64):
                await self.vectors.upsert([
                    self._point(document_id, revision, index, admitted, chunks, embeddings[index])
                    for index in range(start, min(start + 64, len(chunks)))
                ])
            stats["points"] = await self.vectors.count_document(document_id, revision)
            if stats["points"] != len(chunks):
                raise IngestionError("point_count_mismatch")
            artifact = {"source": admitted.source.provenance, "canonical_text": parsed.text,
                        "blocks": [asdict(block) for block in parsed.blocks],
                        "chunks": [asdict(chunk) for chunk in chunks], "section_summaries": summaries}
            destination = _artifact_path(self.settings.processed_path, document_id, revision)
            write = asyncio.create_task(asyncio.to_thread(_write_artifact, destination, artifact))
            try:
                await asyncio.shield(write)
            except asyncio.CancelledError:
                # Cleanup must run after the thread has finished replacing the artifact.
                await asyncio.gather(write, return_exceptions=True)
                raise
            if self.guard is not None:
                await asyncio.to_thread(self.guard.confirm, admitted.source)
            self._finish_stats(stats, started, "ready")
            publication = asyncio.create_task(asyncio.to_thread(
                self.documents.publish, document_id, revision, pages=parsed.page_count,
                summary="\n\n".join(item["summary"] for item in summaries), stats=stats,
            ))
            try:
                await asyncio.shield(publication)
            except asyncio.CancelledError:
                # Once publication commits, preserve the ready record and its points on shutdown.
                stopping = True
                await publication
        except (Exception, asyncio.CancelledError) as error:
            if isinstance(error, GeminiError):
                code = f"gemini_{error.code}"
            elif isinstance(error, (AdmissionError, ParseError, IngestionError)):
                code = str(error)
            elif isinstance(error, asyncio.CancelledError):
                code = "interrupted"
            else:
                code = "storage_or_pipeline_error"
            stats["error"] = code
            self._finish_stats(stats, started, "failed")
            await asyncio.to_thread(self.documents.fail, document_id, code, stats)
            try:
                await _cleanup(self.documents, self.vectors, self.settings.processed_path, document_id, revision)
                stats["points"] = 0
                await asyncio.to_thread(self.documents.fail, document_id, code, stats)
            except Exception as cleanup_error:
                stats["warnings"].append(f"cleanup_deferred:{type(cleanup_error).__name__}")
            if isinstance(error, asyncio.CancelledError):
                raise
        if stopping:
            raise asyncio.CancelledError
        return stats

    def _finish_stats(self, stats: dict, started: float, status: str) -> None:
        stats.update(sqlite_status=status, elapsed_seconds=round(monotonic() - started, 3))
        if self.requests is not None:
            stats.update(self.requests.snapshot())

    def _point(self, document_id: str, revision: str, index: int, admitted: AdmittedDocument,
               chunks: list[Chunk], vector: list[float]) -> models.PointStruct:
        chunk = chunks[index]
        return models.PointStruct(id=_point_id(document_id, revision, index), vector=vector, payload={
            "document_id": document_id, "index_revision": revision, "university_id": "margulan",
            "source_id": admitted.source.source_id, "source_scope": admitted.source.source_scope,
            "title": admitted.document.title, "category": admitted.document.category, "language": admitted.document.language,
            "section": chunk.section, "clause": ", ".join(chunk.clauses) or None, "page_start": chunk.page_start,
            "page_end": chunk.page_end, "chunk_index": index, "token_count": chunk.token_count, "text": chunk.text,
            "document_char_start": chunk.start, "document_char_end": chunk.end, "block_indices": list(chunk.block_indices),
            "previous_chunk_id": _point_id(document_id, revision, index - 1) if index else None,
            "next_chunk_id": _point_id(document_id, revision, index + 1) if index + 1 < len(chunks) else None,
        })

    async def verify(self, admitted: AdmittedDocument) -> dict:
        existing = await asyncio.to_thread(self.documents.by_hash, admitted.digest)
        if (existing is None or existing["status"] != "ready" or existing["source_id"] != admitted.source.source_id
                or existing["source_scope"] != admitted.source.source_scope):
            raise IngestionError("document_not_ready")
        document_id, revision = existing["id"], existing["index_revision"]
        active = await asyncio.to_thread(self.documents.ready_revisions)
        if (document_id, revision) not in active or revision != index_revision(admitted.source, self.settings):
            raise IngestionError("inactive_revision")

        def read_files():
            with self.files.open(existing["storage_key"]) as original:
                if sha256(original.read(self.files.max_bytes + 1)).hexdigest() != admitted.digest:
                    raise IngestionError("stored_original_hash_mismatch")
            path = _artifact_path(self.settings.processed_path, document_id, revision)
            return json.loads(path.read_text(encoding="utf-8"))

        artifact = await asyncio.to_thread(read_files)
        chunks = artifact["chunks"]
        points = await self.vectors.inspect_document(document_id)
        expected = {_point_id(document_id, revision, i): (i, chunk) for i, chunk in enumerate(chunks)}
        if len(points) != existing["chunk_count"] or {str(point.id) for point in points} != expected.keys():
            raise IngestionError("point_set_mismatch")
        for point in points:
            index, chunk = expected[str(point.id)]
            payload = point.payload or {}
            vector = point.vector
            if (
                payload.get("index_revision") != revision or payload.get("chunk_index") != index
                or payload.get("text") != chunk["text"]
                or artifact["canonical_text"][chunk["start"]:chunk["end"]] != chunk["text"]
                or not isinstance(vector, list) or len(vector) != self.settings.gemini_embedding_dimensions
                or not math.isclose(math.hypot(*vector), 1, abs_tol=1e-6)
            ):
                raise IngestionError("point_integrity_mismatch")
        # Probe the existing retrieval filter with a stored document vector; no provider call.
        matches = await self.vectors.search(points[0].vector, [(document_id, revision)], limit=1)
        if not matches or str(matches[0].id) not in expected:
            raise IngestionError("ready_filter_mismatch")
        return {**json.loads(existing["statistics"]), "verified_points": len(points)}
