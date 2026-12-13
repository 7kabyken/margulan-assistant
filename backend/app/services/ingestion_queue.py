import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from io import BytesIO

from app.repositories.documents import CorpusSource, NewDocument
from app.services.admission import AdmissionError
from app.services.ingestion import Ingestion

logger = logging.getLogger(__name__)


class QueueUnavailable(RuntimeError):
    pass


class DuplicateDocument(ValueError):
    pass


@dataclass(frozen=True)
class Job:
    document_id: str
    source: CorpusSource
    document: NewDocument


class IngestionQueue:
    def __init__(self, ingestion: Ingestion, *, capacity: int = 4, shutdown_timeout: float = 10):
        self.ingestion = ingestion
        self._jobs: asyncio.Queue[Job] = asyncio.Queue(maxsize=capacity)
        self._submit_lock = asyncio.Lock()
        self._shutdown_timeout = shutdown_timeout
        self._closing = False
        self._worker = asyncio.create_task(self._consume())

    def _persist(self, source: CorpusSource, document: NewDocument, content: bytes) -> sqlite3.Row:
        documents = self.ingestion.documents
        files = self.ingestion.files
        digest = source.provenance["sha256"]
        if documents.by_hash(digest) is not None:
            raise DuplicateDocument
        saved = files.save(BytesIO(content))
        try:
            if saved.sha256 != digest:
                raise AdmissionError("source_hash_mismatch")
            document_id = documents.create(document, saved, source=source)
        except Exception:
            files.remove(saved.key)
            raise
        return documents.get(document_id)

    async def submit(self, source: CorpusSource, document: NewDocument, content: bytes) -> sqlite3.Row:
        async with self._submit_lock:
            if self._closing or self._jobs.full() or self._worker.done():
                raise QueueUnavailable
            persist = asyncio.create_task(asyncio.to_thread(self._persist, source, document, content))
            try:
                row = await asyncio.shield(persist)
            except asyncio.CancelledError:
                row = await persist
                self._jobs.put_nowait(Job(row["id"], source, document))
                raise
            self._jobs.put_nowait(Job(row["id"], source, document))
            return row

    async def _fail(self, job: Job, code: str) -> None:
        try:
            await asyncio.to_thread(self.ingestion.documents.fail, job.document_id, code)
        except Exception as error:
            logger.error("Ingestion failure state could not be written (%s)", type(error).__name__)

    async def _consume(self) -> None:
        while True:
            job = await self._jobs.get()
            try:
                await self.ingestion.ingest_saved(job.document_id, job.source, job.document)
            except asyncio.CancelledError:
                await self._fail(job, "interrupted")
                raise
            except AdmissionError:
                await self._fail(job, "admission_changed")
            except Exception as error:
                logger.error("Queued ingestion failed (%s)", type(error).__name__)
                await self._fail(job, "storage_or_pipeline_error")
            finally:
                self._jobs.task_done()

    async def close(self) -> None:
        async with self._submit_lock:
            self._closing = True
        try:
            await asyncio.wait_for(self._jobs.join(), timeout=self._shutdown_timeout)
        except TimeoutError:
            pass
        finally:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            while not self._jobs.empty():
                await self._fail(self._jobs.get_nowait(), "interrupted")
                self._jobs.task_done()
