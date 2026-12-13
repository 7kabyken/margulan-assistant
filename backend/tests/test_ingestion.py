import asyncio
import json
from io import BytesIO
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import pymupdf
import pytest
from qdrant_client import models

from app.core.config import Settings
from app.repositories.documents import DocumentRepository
from app.repositories.files import FileStore
from app.repositories.vectors import local_vectors
from app.services.admission import AdmissionError, AdmissionGuard
from app.services.chunking import chunk_document
from app.services.gemini import DocumentSummary, GeminiError
from app.services.ingestion import Ingestion, IngestionError, recover_ingestion
from app.services.parser import ParseError, parse_document


@pytest.fixture
def corpus(tmp_path):
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    body = """<main><h1>Учебный тест</h1><h2>Глава 1. Сроки</h2>
    <p>1. Срок подачи заявки — 15.08.2026. Сумма составляет 120 000 тенге.</p>
    <p>2. Правило применяется только при наличии подтверждения.</p></main>""".encode()
    path = raw / "KB-009_fixture.html"
    path.write_bytes(body)
    row = {
        "id": "KB-009", "title": "Изолированный тест ingestion", "status": "approved", "local_format": "html",
        "category": "academic", "url": "https://old.adilet.zan.kz/rus/docs/V1100006976",
        "source_scope": "national", "local_path": path.relative_to(tmp_path).as_posix(),
        "sha256": sha256(body).hexdigest(), "temporal_status": "verified_current", "temporal_checked_on": "2025-03-26",
        "revision_date": "2025-03-26", "valid_from": "2025-04-12", "indexed": False,
        "processing_authorized": True, "excerpt_display_authorized": True, "share_original": False,
        "processing_basis": {"type": "test_only", "law": "test only", "url": "https://old.adilet.zan.kz/"},
    }
    registry = raw.parent / "sources.json"

    def update(**values):
        registry.write_text(json.dumps({"sources": [{**row, **values}]}), encoding="utf-8")

    update()
    settings = Settings(_env_file=None, database_path=tmp_path / "app.db", qdrant_path=tmp_path / "qdrant",
                        processed_path=tmp_path / "processed", documents_path=raw, gemini_embedding_dimensions=768)
    guard = AdmissionGuard(tmp_path, 1024**2)
    return settings, guard, update, path


@pytest.mark.parametrize(("change", "error"), [
    ({"status": "hold"}, "source_not_approved"),
    ({"status": "archive"}, "source_not_approved"),
    ({"excerpt_display_authorized": False}, "source_not_approved"),
    ({"processing_authorized": "true"}, "source_not_approved"),
    ({"confidential": True}, "source_not_approved"),
    ({"url": "https://old.adilet.zan.kz.evil.test/fake"}, "invalid_source_metadata"),
    ({"local_path": "data/raw/../../KB-009_fixture.html"}, "invalid_source_metadata"),
    ({"sha256": "0" * 64}, "source_hash_mismatch"),
    ({"valid_until": "2025-05-01"}, "source_outside_validity"),
])
def test_admission_rejects_untrusted_source(corpus, change, error):
    _, guard, update, _ = corpus
    update(**change)
    with pytest.raises(AdmissionError, match=error):
        guard.admit("KB-009")


def test_html_parser_keeps_spanned_table_headers_and_discards_page_chrome():
    document = parse_document("""<html><body><nav>Menu</nav><main><h2>Глава 2. Размеры</h2>
        <p>1. Размер определяется на 01.09.2026.</p>
        <table><tr><td rowspan="2">№</td><td rowspan="2">Категория</td><td colspan="2">Размер</td></tr>
        <tr><td>2025</td><td>2026</td></tr><tr><td>1</td><td>2</td><td>3</td><td>4</td></tr>
        <tr><td>1</td><td>Бакалавр</td><td>65&nbsp;000</td><td>70 000</td></tr>
        </table><script>Bad content</script></main><footer>Footer</footer></body></html>""".encode(), "html")
    last = document.blocks[-1]
    assert last.section == "Глава 2. Размеры" and last.clause == "1"
    assert last.text == "№: 1 | Категория: Бакалавр | Размер / 2025: 65 000 | Размер / 2026: 70 000"
    assert "65\xa0000" in last.original_text
    assert document.blocks[-2].text == "Нумерация столбцов: 1 | 2 | 3 | 4"
    assert "01.09.2026" in document.text
    assert all(fragment not in document.text for fragment in ("Menu", "Bad content", "Footer"))


@pytest.mark.parametrize(("format", "body"), [
    ("txt", "Глава 1. Условия\r\n\r\n1. Срок 15.08.2026, сумма 120\u00a0000 ₸."),
    ("md", "# Глава 1. Условия\n\n1. Срок **15.08.2026**, сумма 120\u00a0000 ₸."),
])
def test_text_formats_preserve_dates_and_amounts(format, body):
    document = parse_document(body.encode(), format)
    assert document.blocks[0].kind == "heading"
    assert document.blocks[-1].section == "Глава 1. Условия"
    assert "15.08.2026" in document.text and "120 000 ₸" in document.text


def test_pdf_pages_are_preserved_and_scans_fail_closed():
    with pymupdf.open() as pdf:
        pdf.new_page()
        with pytest.raises(ParseError, match="no_text_layer"):
            parse_document(pdf.tobytes(), "pdf")
        page = pdf.new_page()
        page.insert_text((70, 70), "1. Submit before 15.08.2026.")
        document = parse_document(pdf.tobytes(), "pdf")
    assert document.page_count == 2
    assert document.warnings == ["page_without_text:1"]
    assert document.blocks[0].page == 2
    assert document.blocks[0].clause == "1"
    with pytest.raises(ParseError, match="format_mismatch"):
        parse_document(b"fake PDF", "pdf")


def test_recursive_split_overlap_keeps_exact_offsets_and_provider_limit():
    document = parse_document(("Глава 1. Правила\n\n1. " + "Срок составляет 15 дней. " * 400
                               + "\n\nГлава 2. Исключения\n\n2. Исключение применяется отдельно.").encode(), "txt")
    chunks = chunk_document(document, "Правила " * 100)
    assert len(chunks) > 3 and any(a.end > b.start for a, b in zip(chunks, chunks[1:]))
    assert chunks[0].start == 0 and chunks[-1].end == len(document.text)
    assert all(chunk.text == document.text[chunk.start:chunk.end] for chunk in chunks)
    assert all(chunk.token_count <= 800 and len(chunk.embedding_text.encode()) <= 2000 for chunk in chunks)
    assert all("Исключение" not in chunk.text for chunk in chunks if chunk.section == "Глава 1. Правила")
    assert chunks[-1].clauses == ("2",)


def fake_gemini():
    mock = AsyncMock()
    mock.summarize_text.return_value = DocumentSummary(summary="TEST SUMMARY", category="academic", keywords=[])
    mock.embed_documents.side_effect = lambda texts: [[1.0, *([0.0] * 767)] for _ in texts]
    return mock


def repositories(settings):
    documents = DocumentRepository(settings.database_path)
    documents.initialize()
    return documents, FileStore(settings.documents_path, 1024**2)


def test_complete_ingestion_persists_and_duplicate_skips_gemini(corpus):
    settings, guard, _, _ = corpus
    admitted = guard.admit("KB-009")
    documents, files = repositories(settings)
    gemini = fake_gemini()

    async def exercise():
        async with local_vectors(settings) as vectors:
            pipeline = Ingestion(settings, documents, files, vectors, gemini)
            first = await pipeline.ingest(admitted)
            assert first["sqlite_status"] == "ready"
            assert first["vectors"] == first["chunks"] == first["points"]
            assert not json.loads(guard.registry.read_bytes())["sources"][0]["indexed"]
            points = await vectors.inspect_document(first["document_id"])
            assert all("TEST SUMMARY" not in point.payload["text"] for point in points)
            assert all(point.payload["source_scope"] == "national" for point in points)
            await pipeline.verify(admitted)
            guard.mark_indexed(admitted.source)
        gemini.reset_mock()
        async with local_vectors(settings) as vectors:
            pipeline = Ingestion(settings, DocumentRepository(settings.database_path), files, vectors, gemini)
            persisted = await pipeline.verify(guard.admit("KB-009"))
            again = await pipeline.ingest(guard.admit("KB-009"))
            assert again["reused"] and again["revision"] == first["revision"]
            assert persisted["verified_points"] == first["points"] == await vectors.count_all()
            gemini.summarize_text.assert_not_awaited()
            gemini.embed_documents.assert_not_awaited()

    asyncio.run(exercise())


def test_partial_upsert_is_cleaned_and_can_be_retried(corpus, monkeypatch):
    settings, guard, _, _ = corpus
    documents, files = repositories(settings)
    admitted = guard.admit("KB-009")

    async def exercise():
        async with local_vectors(settings) as vectors:
            real_upsert = vectors.upsert

            async def partial(points):
                await real_upsert(points[:1])
                raise OSError("isolated test interruption")

            monkeypatch.setattr(vectors, "upsert", partial)
            pipeline = Ingestion(settings, documents, files, vectors, fake_gemini())
            first = await pipeline.ingest(admitted)
            assert first["sqlite_status"] == "failed" and first["points"] == 0
            assert documents.ready_revisions() == () and await vectors.count_all() == 0
            assert not json.loads(guard.registry.read_bytes())["sources"][0]["indexed"]
            monkeypatch.setattr(vectors, "upsert", real_upsert)
            second = await pipeline.ingest(admitted)
            assert second["document_id"] == first["document_id"] and second["sqlite_status"] == "ready"
            await pipeline.verify(admitted)

    asyncio.run(exercise())


def test_quota_failure_stays_failed_and_never_publishes(corpus):
    settings, guard, _, _ = corpus
    documents, files = repositories(settings)
    mock = fake_gemini()
    mock.embed_documents.side_effect = GeminiError("rate_limited", retryable=True)

    async def exercise():
        async with local_vectors(settings) as vectors:
            stats = await Ingestion(settings, documents, files, vectors, mock).ingest(guard.admit("KB-009"))
            assert stats["error"] == "gemini_rate_limited" and stats["sqlite_status"] == "failed"
            assert await vectors.count_all() == 0 and documents.ready_count() == 0
            mock.embed_documents.assert_awaited_once()

    asyncio.run(exercise())


def test_interrupted_job_and_withdrawn_approval_are_isolated(corpus):
    settings, guard, update, _ = corpus
    documents, files = repositories(settings)
    admitted = guard.admit("KB-009")
    document_id = documents.create(admitted.document, files.save(BytesIO(admitted.content)), source=admitted.source)
    revision = "0" * 64
    documents.start_ingestion(document_id, revision, admitted.source, admitted.document)
    documents.advance(document_id, "embedding")
    documents.advance(document_id, "indexing")

    async def exercise():
        async with local_vectors(settings) as vectors:
            await vectors.upsert([models.PointStruct(id=str(uuid4()), vector=[1.0, *([0.0] * 767)],
                                  payload={"document_id": document_id, "index_revision": revision})])
            assert await vectors.count_all() == 1 and documents.ready_revisions() == ()
            async with local_vectors(settings) as second_owner:
                assert second_owner is None
        async with local_vectors(settings) as vectors:
            await recover_ingestion(documents, vectors, settings, guard)
            assert documents.get(document_id)["error_code"] == "interrupted"
            assert await vectors.count_all() == 0
            pipeline = Ingestion(settings, documents, files, vectors, fake_gemini())
            first = await pipeline.ingest(admitted)
            await pipeline.verify(admitted)
            update(revision_date="2025-03-27")
            await recover_ingestion(documents, vectors, settings, guard)
            assert documents.ready_revisions() == () and await vectors.count_all() == 0
            replacement = guard.admit("KB-009")
            second = await pipeline.ingest(replacement)
            assert second["revision"] != first["revision"] and second["document_id"] == document_id
            await pipeline.verify(replacement)
            update(status="hold")
            await recover_ingestion(documents, vectors, settings, guard)
            assert documents.get(document_id)["error_code"] == "admission_changed"
            assert await vectors.count_all() == 0 and documents.ready_revisions() == ()
            with pytest.raises(IngestionError, match="document_not_ready"):
                await pipeline.verify(admitted)

    asyncio.run(exercise())
