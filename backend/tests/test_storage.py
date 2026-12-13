import asyncio
import sqlite3
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from pydantic import ValidationError
from qdrant_client import QdrantClient, models

from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository, NewDocument
from app.repositories.files import FileStore, FileTooLarge
from app.repositories.vectors import local_vectors


def test_migration_matches_canonical_contract():
    assert (REPO_ROOT / "backend/migrations/schema.sql").read_bytes() == (
        REPO_ROOT / "contracts/schema.sql"
    ).read_bytes()


def test_raw_store_persists_and_rolls_back_failed_writes(tmp_path):
    root = tmp_path / "raw"
    store = FileStore(root, max_bytes=4)
    saved = store.save(BytesIO(b"test"))
    with FileStore(root, max_bytes=4).open(saved.key) as file:
        assert file.read() == b"test"
    assert saved.sha256 == sha256(b"test").hexdigest()
    assert saved.size_bytes == 4

    with pytest.raises(FileTooLarge):
        store.save(BytesIO(b"large"))
    with pytest.raises(ValueError, match="empty"):
        store.save(BytesIO())
    with pytest.raises(ValueError, match="storage key"):
        store.open("../private.txt")

    class BrokenStream(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError("test read failure")
            return super().read(1)

    with pytest.raises(OSError, match="test read failure"):
        store.save(BrokenStream(b"partial"))
    assert [file.name for file in root.iterdir()] == [saved.key]
    store.remove(saved.key)
    store.remove(saved.key)
    assert not list(root.iterdir())


def test_raw_store_rejects_symlink_outside_storage(tmp_path):
    root = tmp_path / "raw"
    root.mkdir()
    private = tmp_path / "private.txt"
    private.write_text("private test file", encoding="utf-8")
    key = uuid4().hex
    try:
        (root / key).symlink_to(private)
    except OSError:
        pytest.skip("The test filesystem does not allow symlinks")

    store = FileStore(root, max_bytes=100)
    with pytest.raises(ValueError, match="storage path"):
        store.open(key)
    with pytest.raises(ValueError, match="storage path"):
        store.remove(key)
    assert private.read_text(encoding="utf-8") == "private test file"


def test_sqlite_persists_document_and_deduplicates_by_hash(tmp_path):
    path = tmp_path / "sqlite" / "margulan.db"
    documents = DocumentRepository(path)
    documents.initialize()
    files = FileStore(tmp_path / "raw", max_bytes=100)
    document = NewDocument(
        title="Test document", original_filename="test.txt", format="txt", category="other",
        processing_authorized=True, source_url="https://example.com/test",
    )
    stored = files.save(BytesIO(b"test document"))
    document_id = documents.create(document, stored)
    duplicate = files.save(BytesIO(b"test document"))
    with pytest.raises(sqlite3.IntegrityError, match="documents.sha256"):
        documents.create(document, duplicate)
    files.remove(duplicate.key)

    reopened = DocumentRepository(path)
    reopened.initialize()
    row = reopened.get(document_id)
    assert row["storage_key"] == stored.key
    assert row["status"] == "uploaded"
    assert row["sha256"] == stored.sha256
    assert reopened.ready_count() == 0
    with closing(sqlite3.connect(path)) as sqlite:
        assert sqlite.execute("PRAGMA user_version").fetchone() == (2,)
        assert sqlite.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert sqlite.execute("SELECT count(*) FROM documents").fetchone() == (1,)
    with files.open(row["storage_key"]) as original:
        assert original.read() == b"test document"


def test_sqlite_rejects_newer_schema(tmp_path):
    path = tmp_path / "margulan.db"
    with closing(sqlite3.connect(path)) as sqlite:
        sqlite.execute("PRAGMA user_version = 9")
    with pytest.raises(RuntimeError, match="schema version"):
        DocumentRepository(path).initialize()
    with closing(sqlite3.connect(path)) as sqlite:
        assert sqlite.execute("PRAGMA user_version").fetchone() == (9,)


@pytest.mark.parametrize("metadata", [
    {"processing_authorized": False, "share_original": True},
    {"processing_authorized": True},
    {"processing_authorized": True, "source_url": "file:///tmp/test.txt"},
    {"processing_authorized": True, "share_original": True, "temporal_status": "verified_current"},
])
def test_document_requires_valid_authorization_and_metadata(metadata):
    with pytest.raises(ValidationError):
        NewDocument(title="Test", original_filename="test.txt", format="txt", category="other", **metadata)


def _point(document_id: str, revision: str) -> models.PointStruct:
    return models.PointStruct(
        id=str(uuid4()), vector=[1.0, 0.0],
        payload={"document_id": document_id, "index_revision": revision},
    )


def test_qdrant_persists_and_filters_exact_ready_revisions(tmp_path):
    settings = Settings(_env_file=None, qdrant_path=tmp_path / "index", gemini_embedding_dimensions=2)
    documents = DocumentRepository(tmp_path / "margulan.db")
    documents.initialize()
    cases = [
        ("first", "rev-a", "ready", "unknown", None, None),
        ("second", "rev-b", "ready", "unknown", None, None),
        ("draft", "rev-a", "indexing", "unknown", None, None),
        ("failed", "rev-b", "failed", "unknown", None, None),
        ("deleting", "rev-a", "deleting", "unknown", None, None),
        ("archive", "rev-a", "ready", "archived", None, None),
        ("expired", "rev-a", "ready", "unknown", None, "2000-01-01"),
        ("future", "rev-a", "ready", "unknown", "2999-01-01", None),
    ]
    with closing(sqlite3.connect(documents.path)) as sqlite, sqlite:
        for index, (name, revision, status, temporal_status, valid_from, valid_until) in enumerate(cases):
            sqlite.execute(
                """
                INSERT INTO documents (
                    id, title, original_filename, storage_key, sha256, format, size_bytes, category,
                    processing_authorized, share_original, status, chunk_count, index_revision,
                    created_at, updated_at, error_code, temporal_status, valid_from, valid_until
                ) VALUES (?, 'Test', 'test.txt', ?, ?, 'txt', 1, 'other', 1, 1, ?, 1, ?,
                          'test', 'test', 'test', ?, ?, ?)
                """,
                (name, name, f"{index:064x}", status, revision, temporal_status, valid_from, valid_until),
            )

    points = [_point(name, revision) for name, revision, *_ in cases]
    points += [_point("first", "rev-b"), _point("second", "rev-a"), _point("unknown", "rev-a")]

    async def exercise():
        async with local_vectors(settings) as vectors:
            assert vectors is not None
            await vectors.upsert(points)
        async with local_vectors(settings) as vectors:
            assert vectors is not None
            assert await vectors.search([1.0, 0.0], (), limit=10) == []
            pairs = documents.ready_revisions()
            assert pairs == (("first", "rev-a"), ("second", "rev-b"))
            matches = await vectors.search([1.0, 0.0], pairs, limit=10)
            assert {hit.id for hit in matches} == {points[0].id, points[1].id}

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["model", "size", "distance", "missing fingerprint"])
def test_incompatible_qdrant_is_unavailable_and_preserved(tmp_path, change):
    path = tmp_path / "index"
    settings = Settings(_env_file=None, qdrant_path=path, gemini_embedding_dimensions=2)

    async def exercise():
        async with local_vectors(settings) as vectors:
            assert vectors is not None
            await vectors.upsert([_point("first", "rev-a")])
        if change in ("distance", "missing fingerprint"):
            with closing(QdrantClient(path=str(path))) as client:
                metadata = client.get_collection(settings.qdrant_collection).config.metadata
                client.delete_collection(settings.qdrant_collection)
                client.create_collection(
                    settings.qdrant_collection,
                    vectors_config=models.VectorParams(
                        size=2, distance=models.Distance.DOT if change == "distance" else models.Distance.COSINE
                    ),
                    metadata=metadata if change == "distance" else None,
                )
                client.upsert(settings.qdrant_collection, [_point("first", "rev-a")])
        altered = settings
        if change == "model":
            altered = settings.model_copy(update={"gemini_embedding_model": "different-model"})
        if change == "size":
            altered = settings.model_copy(update={"gemini_embedding_dimensions": 3})
        async with local_vectors(altered) as vectors:
            assert vectors is None
        with closing(QdrantClient(path=str(path))) as client:
            assert client.collection_exists(settings.qdrant_collection)
            assert client.count(settings.qdrant_collection).count == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("invalid", [
    {"gemini_embedding_model": " "}, {"gemini_embedding_dimensions": 0},
    {"max_upload_size_mb": 21}, {"qdrant_collection": ""},
])
def test_invalid_storage_configuration(invalid):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **invalid)
