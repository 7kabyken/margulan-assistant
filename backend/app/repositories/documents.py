import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AnyHttpUrl, AwareDatetime, BaseModel, StringConstraints, model_validator

from app.repositories.files import StoredFile

_SCHEMA = Path(__file__).resolve().parents[2] / "migrations" / "schema.sql"
_INGESTION_SCHEMA = _SCHEMA.with_name("ingestion.sql")
_SCHEMA_VERSION = 2
_READY = "status = 'ready' AND processing_authorized = 1 AND index_revision IS NOT NULL AND chunk_count > 0"


class NewDocument(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    original_filename: str
    format: Literal["pdf", "txt", "md", "html"]
    category: Literal["academic", "procedures", "financial", "campus_life", "mobility", "contacts", "other"]
    processing_authorized: Literal[True]
    language: Literal["ru", "kk", "en", "mixed", "unknown"] = "unknown"
    source_url: AnyHttpUrl | None = None
    share_original: bool = False
    version: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    temporal_status: Literal["unknown", "verified_current", "archived"] = "unknown"
    temporal_checked_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_metadata(self):
        if self.source_url is None and not self.share_original:
            raise ValueError("A source URL or permission to share the original is required")
        if self.temporal_status == "verified_current" and self.temporal_checked_at is None:
            raise ValueError("A verification timestamp is required")
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError("Invalid validity interval")
        return self


@dataclass(frozen=True)
class CorpusSource:
    source_id: str
    source_scope: Literal["national", "university"]
    provenance: dict


@dataclass(frozen=True)
class ReadyDocument:
    id: str
    index_revision: str
    source_id: str
    source_scope: Literal["national", "university"]
    title: str
    source_url: str | None
    share_original: bool
    version: str | None
    temporal_status: Literal["unknown", "verified_current"]
    temporal_checked_at: str | None
    valid_from: str | None
    valid_until: str | None


class DocumentRepository:
    def __init__(self, path: Path):
        self.path = path

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents'").fetchone():
                    raise RuntimeError("SQLite documents schema has no version")
                # The v1 migration is transactional and safe to run again on a new database.
                connection.executescript(_SCHEMA.read_text(encoding="utf-8"))
                version = 1
            if version == 1:
                connection.executescript(_INGESTION_SCHEMA.read_text(encoding="utf-8"))
            elif version != _SCHEMA_VERSION:
                raise RuntimeError("Unsupported SQLite schema version")
            if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise RuntimeError("SQLite could not enable WAL")
        self.ready_count()

    @contextmanager
    def _connect(self):
        # mode=rw prevents accidentally recreating a database removed after startup.
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode=rw", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection

    def create(self, document: NewDocument, stored: StoredFile, *, source: CorpusSource | None = None) -> str:
        now = datetime.now(UTC).isoformat()
        values = document.model_dump(mode="json")
        if document.temporal_checked_at is not None:
            values["temporal_checked_at"] = document.temporal_checked_at.astimezone(UTC).isoformat()
        document_id = str(uuid4())
        values.update(id=document_id, storage_key=stored.key, sha256=stored.sha256,
                      size_bytes=stored.size_bytes, now=now)
        with self._connect() as connection, connection:
            connection.execute(
                """
                INSERT INTO documents (
                    id, title, original_filename, storage_key, sha256, format, size_bytes,
                    category, language, source_url, processing_authorized, share_original,
                    version, valid_from, valid_until, temporal_status, temporal_checked_at,
                    created_at, updated_at
                ) VALUES (
                    :id, :title, :original_filename, :storage_key, :sha256, :format, :size_bytes,
                    :category, :language, :source_url, :processing_authorized, :share_original,
                    :version, :valid_from, :valid_until, :temporal_status, :temporal_checked_at,
                    :now, :now
                )
                """,
                values,
            )
            if source is not None:
                connection.execute(
                    "INSERT INTO ingestion (document_id, source_id, source_scope, provenance) VALUES (?, ?, ?, ?)",
                    (document_id, source.source_id, source.source_scope, json.dumps(source.provenance, ensure_ascii=False)),
                )
        return document_id

    def get(self, document_id: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            return connection.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()

    def list_all(self) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute("SELECT * FROM documents ORDER BY created_at DESC, id").fetchall()

    def mark_deleting(self, document_id: str) -> sqlite3.Row | None:
        with self._connect() as connection, connection:
            connection.execute(
                "UPDATE documents SET status = 'deleting', updated_at = ? "
                "WHERE id = ? AND status IN ('ready', 'failed')",
                (datetime.now(UTC).isoformat(), document_id),
            )
            return connection.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()

    def deleting(self) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute("SELECT * FROM documents WHERE status = 'deleting'").fetchall()

    def finish_deleting(self, document_id: str) -> None:
        with self._connect() as connection, connection:
            connection.execute(
                "DELETE FROM ingestion WHERE document_id IN (SELECT id FROM documents WHERE id = ? AND status = 'deleting')",
                (document_id,),
            )
            connection.execute("DELETE FROM documents WHERE id = ? AND status = 'deleting'", (document_id,))

    def ready_count(self) -> int:
        with self._connect() as connection:
            return connection.execute(f"SELECT count(*) FROM documents WHERE {_READY}").fetchone()[0]

    def by_hash(self, digest: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            return connection.execute(
                "SELECT documents.*, ingestion.source_id, ingestion.source_scope, ingestion.statistics "
                "FROM documents LEFT JOIN ingestion ON ingestion.document_id = documents.id WHERE sha256 = ?",
                (digest,),
            ).fetchone()

    def start_ingestion(self, document_id: str, revision: str, source: CorpusSource, document: NewDocument) -> None:
        with self._connect() as connection, connection:
            self._change(connection, document_id, "processing", allowed=("uploaded", "ready", "failed"))
            connection.execute(
                """UPDATE documents SET title = ?, category = ?, source_url = ?, language = ?,
                    share_original = ?, version = ?, valid_from = ?, valid_until = ?, temporal_status = ?,
                    temporal_checked_at = ?, index_revision = NULL, summary = NULL, page_count = NULL,
                    chunk_count = 0, error_code = NULL, error_message = NULL WHERE id = ?""",
                (document.title, document.category, str(document.source_url), document.language,
                 document.share_original, document.version,
                 document.valid_from.isoformat() if document.valid_from else None,
                 document.valid_until.isoformat() if document.valid_until else None,
                 document.temporal_status, document.temporal_checked_at.isoformat() if document.temporal_checked_at else None,
                 document_id),
            )
            connection.execute(
                "UPDATE ingestion SET pending_revision = ?, source_scope = ?, provenance = ?, statistics = NULL WHERE document_id = ?",
                (revision, source.source_scope, json.dumps(source.provenance, ensure_ascii=False), document_id),
            )

    def _change(self, connection, document_id: str, status: str, *, allowed: tuple[str, ...]) -> None:
        slots = ",".join("?" for _ in allowed)
        cursor = connection.execute(
            f"UPDATE documents SET status = ?, updated_at = ? WHERE id = ? AND status IN ({slots})",
            (status, datetime.now(UTC).isoformat(), document_id, *allowed),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("Unexpected document state")

    def advance(self, document_id: str, status: Literal["embedding", "indexing"]) -> None:
        previous = {"embedding": "processing", "indexing": "embedding"}[status]
        with self._connect() as connection, connection:
            self._change(connection, document_id, status, allowed=(previous,))

    def publish(self, document_id: str, revision: str, *, pages: int | None, summary: str, stats: dict) -> None:
        with self._connect() as connection, connection:
            job = connection.execute("SELECT * FROM ingestion WHERE document_id = ?", (document_id,)).fetchone()
            if job is None or job["pending_revision"] != revision:
                raise RuntimeError("Unexpected index revision")
            cursor = connection.execute(
                """UPDATE documents SET status = 'ready', index_revision = ?, chunk_count = ?, page_count = ?,
                    summary = ?, updated_at = ? WHERE id = ? AND status = 'indexing'""",
                (revision, stats["chunks"], pages, summary, datetime.now(UTC).isoformat(), document_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Unexpected publication state")
            connection.execute(
                "UPDATE ingestion SET pending_revision = NULL, statistics = ? WHERE document_id = ?",
                (json.dumps(stats, ensure_ascii=False), document_id),
            )

    def fail(self, document_id: str, code: str, stats: dict | None = None) -> None:
        with self._connect() as connection, connection:
            connection.execute(
                """UPDATE documents SET status = 'failed', index_revision = NULL, chunk_count = 0,
                    error_code = ?, updated_at = ? WHERE id = ?
                    AND status IN ('uploaded','processing','embedding','indexing')""",
                (code, datetime.now(UTC).isoformat(), document_id),
            )
            connection.execute("UPDATE ingestion SET statistics = ? WHERE document_id = ? "
                               "AND (SELECT status FROM documents WHERE id = ?) = 'failed'",
                               (json.dumps(stats, ensure_ascii=False) if stats else None, document_id, document_id))

    def has_managed_documents(self) -> bool:
        with self._connect() as connection:
            return connection.execute("SELECT 1 FROM ingestion LIMIT 1").fetchone() is not None

    def recover(self, approved_revisions: dict[str, str] | None) -> list[tuple[str, str | None]]:
        """Isolate interrupted, withdrawn and replaced documents before deleting any points."""
        with self._connect() as connection, connection:
            rows = connection.execute(
                "SELECT d.id, d.status, d.index_revision, i.source_id, i.pending_revision "
                "FROM documents d JOIN ingestion i ON i.document_id = d.id"
            ).fetchall()
            cleanup = []
            for row in rows:
                code = None
                pending = row["pending_revision"]
                if row["status"] in ("uploaded", "processing", "embedding", "indexing"):
                    code = "interrupted"
                elif row["status"] == "ready" and approved_revisions is not None and (
                    approved_revisions.get(row["source_id"]) != row["index_revision"]
                ):
                    code = "admission_changed"
                    pending = row["index_revision"]
                if code:
                    connection.execute(
                        "UPDATE documents SET status = 'failed', index_revision = NULL, chunk_count = 0, "
                        "error_code = ?, updated_at = ? WHERE id = ?",
                        (code, datetime.now(UTC).isoformat(), row["id"]),
                    )
                    connection.execute("UPDATE ingestion SET pending_revision = ? WHERE document_id = ?",
                                       (pending, row["id"]))
                if code or (row["status"] == "failed" and pending):
                    cleanup.append((row["id"], pending))
            return cleanup

    def finish_cleanup(self, document_id: str) -> None:
        with self._connect() as connection, connection:
            connection.execute(
                "UPDATE ingestion SET pending_revision = NULL WHERE document_id = ? "
                "AND (SELECT status FROM documents WHERE id = ?) = 'failed'",
                (document_id, document_id),
            )

    def ready_revisions(self) -> tuple[tuple[str, str], ...]:
        today = datetime.now(UTC).date().isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT id, index_revision FROM documents
                WHERE {_READY} AND temporal_status <> 'archived'
                AND (valid_from IS NULL OR valid_from <= :today)
                AND (valid_until IS NULL OR valid_until >= :today)
                ORDER BY id
                """,
                {"today": today},
            )
            return tuple((row["id"], row["index_revision"]) for row in rows)

    def ready_corpus(self) -> tuple[ReadyDocument, ...]:
        today = datetime.now(UTC).date().isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT d.id, d.index_revision, i.source_id, i.source_scope, d.title, d.source_url,
                       d.share_original, d.version, d.temporal_status, d.temporal_checked_at,
                       d.valid_from, d.valid_until
                FROM documents d JOIN ingestion i ON i.document_id = d.id
                WHERE {_READY} AND temporal_status <> 'archived'
                AND (valid_from IS NULL OR valid_from <= :today)
                AND (valid_until IS NULL OR valid_until >= :today)
                ORDER BY d.id
                """,
                {"today": today},
            )
            return tuple(ReadyDocument(**row) for row in rows)
