import asyncio
import json
from contextlib import asynccontextmanager
from hashlib import sha256
from threading import Event, Timer
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.auth import OPERATOR_HEADER
from app.main import create_app
from app.repositories.documents import DocumentRepository
from app.services.gemini import DocumentSummary, GeminiError
from app.services.ingestion_queue import IngestionQueue
from test_rag import VECTOR, corpus, stub

BASE = "/api/v1"
OPERATOR = {OPERATOR_HEADER: "test"}
QUESTION = {"question": "Сколько минут длится один академический час?"}


def assert_nothing_searchable(client):
    response = client.post(BASE + "/search", headers=OPERATOR, json={"query": "академический час"})
    assert response.status_code == 200
    trace = response.json()["retrieval"]
    assert trace["candidates"] == trace["selected_context"] == []


@pytest.fixture
def api(corpus, monkeypatch):
    settings, documents, guard, rows = corpus
    settings.max_upload_size_mb = 1
    gemini = stub()
    gemini.summarize_text.return_value = DocumentSummary(summary="Резюме", category="academic", keywords=[])
    gemini.embed_documents.side_effect = lambda texts: [VECTOR] * len(texts)

    @asynccontextmanager
    async def open_mock(_settings):
        yield gemini

    monkeypatch.setattr("app.main.open_gemini", open_mock)
    rows[0]["share_original"] = True
    guard.registry.write_text(json.dumps({"sources": rows}), encoding="utf-8")
    app = create_app(settings, registry_root=guard.root)
    return TestClient(app, base_url="http://testserver"), gemini, documents, guard, rows


def upload(client, guard, row, *, content=None, name="rules.txt", changes=None):
    data = {"title": row["title"], "category": row["category"], "source_url": row["url"],
            "processing_authorized": "true"}
    data.update(changes or {})
    if content is None:
        content = (guard.root / row["local_path"]).read_bytes()
    return client.post(BASE + "/documents", headers=OPERATOR, data=data, files={
        "file": (name, content, "application/octet-stream"),
    })


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "request_id", "message", "retryable"}
    assert body["code"] == code
    assert UUID(body["request_id"]).version == 4
    assert "test-secret-marker" not in response.text


def wait_for_document(client, document_id, status):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = client.get(f"{BASE}/documents/{document_id}", headers=OPERATOR)
        assert response.status_code == 200
        row = response.json()
        if row["status"] == status:
            return row
        if row["status"] == "failed":
            pytest.fail(f"unexpected ingestion failure: {row['error_code']}")
        sleep(0.01)
    pytest.fail(f"ingestion did not reach {status}")


def test_document_lifecycle_and_corpus_integrity(api):
    client, gemini, documents, guard, rows = api
    release = Event()

    async def wait_for_release(_):
        assert await asyncio.to_thread(release.wait, 5)
        return gemini.summarize_text.return_value

    gemini.summarize_text.side_effect = wait_for_release
    with client:
        try:
            accepted = upload(client, guard, rows[0])
            assert accepted.status_code == 202, accepted.text
            created = accepted.json()
            assert created["status"] == "uploaded"
            assert created["chunk_count"] == 0
            document_id = created["id"]
            row = documents.get(document_id)
            assert row["sha256"] == rows[0]["sha256"]
            with client.app.state.files.open(row["storage_key"]) as file:
                assert file.read() == (guard.root / rows[0]["local_path"]).read_bytes()
            wait_for_document(client, document_id, "processing")
            assert_error(client.get(f"{BASE}/documents/{document_id}/file"), 403, "original_not_permitted")
            assert_error(client.delete(f"{BASE}/documents/{document_id}", headers=OPERATOR),
                         409, "document_ingestion_in_progress")
            assert client.get(BASE + "/health").json()["ready_documents"] == 0
            assert_nothing_searchable(client)
            assert_error(upload(client, guard, rows[0]), 409, "duplicate_document")
        finally:
            release.set()
        ready = wait_for_document(client, document_id, "ready")
        assert ready["summary"] == "Резюме" and ready["chunk_count"] > 0
        assert client.get(BASE + "/documents", headers=OPERATOR).json() == {"items": [ready], "total": 1}
        assert client.get(BASE + "/health").json()["ready_documents"] == 1
        original = client.get(f"{BASE}/documents/{document_id}/file")
        assert original.status_code == 200
        assert original.headers["content-type"] == "application/octet-stream"
        assert original.headers["content-disposition"].startswith("attachment")
        assert original.headers["x-content-type-options"] == "nosniff"
        saved_revision = documents.ready_revisions()
        assert_error(upload(client, guard, rows[0]), 409, "duplicate_document")
        assert documents.ready_revisions() == saved_revision
        assert gemini.embed_documents.await_count == 1
    with client:
        assert documents.ready_revisions() == saved_revision
        assert client.get(BASE + "/health").json()["ready_documents"] == 1
        rows[0]["share_original"] = False
        guard.registry.write_text(json.dumps({"sources": rows}), encoding="utf-8")
        assert_error(client.get(f"{BASE}/documents/{document_id}/file"), 403, "original_not_permitted")
        assert client.delete(f"{BASE}/documents/{document_id}", headers=OPERATOR).status_code == 204
        assert client.get(BASE + "/health").json()["ready_documents"] == 0
        assert_error(client.get(f"{BASE}/documents/{document_id}", headers=OPERATOR), 404, "document_not_found")
        assert not client.app.state.files.root.joinpath(row["storage_key"]).exists()
        assert not client.app.state.settings.processed_path.joinpath(document_id).exists()


def test_chat_search_and_auth(api):
    client, gemini, _, guard, rows = api
    id_ = str(uuid4())
    with client:
        for method, path, kwargs in [
            ("GET", "/documents", {}), ("POST", "/documents", {"content": "malformed"}),
            ("GET", f"/documents/{id_}", {}), ("DELETE", f"/documents/{id_}", {}),
            ("POST", "/search", {"json": {"query": "академический час"}}),
            ("POST", "/chat", {"json": {**QUESTION, "include_debug": True}}),
        ]:
            for headers in ({}, {OPERATOR_HEADER: "test-secret-marker"}):
                assert_error(client.request(method, BASE + path, headers=headers, **kwargs),
                             401, "operator_unauthorized")
        refused = client.post(BASE + "/chat", json=QUESTION).json()
        assert refused["status"] == "insufficient_context"
        assert refused["claims"] == refused["evidence"] == refused["sources"] == []
        assert refused["debug"] is None
        gemini.embed_query.assert_not_awaited()
        gemini.generate_structured.assert_not_awaited()

        accepted = upload(client, guard, rows[0])
        assert accepted.status_code == 202, accepted.text
        wait_for_document(client, accepted.json()["id"], "ready")
        request = {"query": "академический час", "candidate_top_k": 3, "context_top_k": 1, "threshold": 0.99}
        search = client.post(BASE + "/search", json=request, headers=OPERATOR)
        assert search.status_code == 200, search.text
        trace = search.json()["retrieval"]
        assert trace["context_top_k"] == 1 and trace["threshold"] == 0.99
        assert trace["candidates"][0]["score"] == pytest.approx(1)
        assert trace["selected_chunk_ids"] == [source["chunk_id"] for source in trace["selected_context"]]
        default = client.post(BASE + "/search", json={"query": "академический час"}, headers=OPERATOR).json()
        assert default["retrieval"]["threshold"] == 0.65
        assert default["retrieval"]["context_top_k"] == 5
        small = client.post(BASE + "/search", json={"query": "академический час", "candidate_top_k": 1},
                            headers=OPERATOR).json()
        assert small["retrieval"]["context_top_k"] == 1
        gemini.generate_structured.assert_not_awaited()

        answered = client.post(BASE + "/chat", json=QUESTION)
        assert answered.status_code == 200, answered.text
        body = answered.json()
        assert body["status"] == "answered" and body["debug"] is None and body["claims"]
        evidence = {item["id"]: item for item in body["evidence"]}
        sources = {item["chunk_id"]: item for item in body["sources"]}
        for claim in body["claims"] + body["action_plan"]:
            assert claim["evidence_ids"] and set(claim["evidence_ids"]) <= evidence.keys()
        for item in evidence.values():
            text = sources[item["chunk_id"]]["text"]
            assert text[item["char_start"]:item["char_end"]] == item["quote"]
        debug = client.post(BASE + "/chat", json={**QUESTION, "include_debug": True}, headers=OPERATOR)
        assert debug.status_code == 200
        data = debug.json()["debug"]
        assert data["semantic_check"] == "passed" and data["citation_checks_passed"] is True
        assert data["original_question"] == QUESTION["question"]
        assert data["gemini_http_attempts"] == 0  # The test adapter does not send any HTTP requests.
        assert data["supplemental_retrieval"] is None
        assert data["retrieval"]["selected_context"][0]["text"] == trace["selected_context"][0]["text"]
        assert {"embedding", "retrieval", "interpretation", "generation", "semantic_validation", "total"} <= data["timings_ms"].keys()


def test_invalid_requests_and_uploads(api):
    client, gemini, _, guard, rows = api
    row = rows[0]
    with client:
        for question in (" ", "x" * 2001, "\x00"):
            assert_error(client.post(BASE + "/chat", json={"question": question}), 422, "invalid_request")
        assert_error(client.post(BASE + "/chat", json={**QUESTION, "history": [{"role": "system", "content": "x"}]}),
                     422, "invalid_request")
        assert_error(client.post(BASE + "/search", headers=OPERATOR,
                                 json={"query": "q", "candidate_top_k": 1, "context_top_k": 2}),
                     422, "invalid_request")
        assert_error(client.get(BASE + "/documents/not-a-uuid", headers=OPERATOR), 422, "invalid_request")
        for kwargs, status, code in [
            ({"name": "../rules.txt"}, 422, "unsafe_filename"),
            ({"name": "rules.exe"}, 415, "unsupported_file_format"),
            ({"name": "rules.pdf"}, 415, "file_format_mismatch"),
            ({"content": b"x" * (1024**2 + 1)}, 413, "file_too_large"),
            ({"content": b"x" * (2 * 1024**2)}, 413, "file_too_large"),
            ({"content": b""}, 422, "empty_file"),
            ({"content": b"unregistered"}, 403, "source_not_approved"),
            ({"changes": {"processing_authorized": "false"}}, 403, "processing_not_authorized"),
            ({"changes": {"version": "forged"}}, 403, "source_metadata_mismatch"),
        ]:
            assert_error(upload(client, guard, row, **kwargs), status, code)
        row["status"] = "hold"
        guard.registry.write_text(json.dumps({"sources": rows}), encoding="utf-8")
        assert_error(upload(client, guard, row), 403, "source_not_approved")
        assert client.get(BASE + "/documents", headers=OPERATOR).json()["total"] == 0
        assert not client.app.state.files.root.exists()
        gemini.summarize_text.assert_not_awaited()


@pytest.mark.parametrize(("code", "status"), [
    ("rate_limited", 429), ("unavailable", 503), ("timeout", 504), ("invalid_output", 502),
])
def test_provider_errors(api, code, status):
    client, gemini, _, guard, rows = api
    with client:
        accepted = upload(client, guard, rows[0])
        assert accepted.status_code == 202, accepted.text
        wait_for_document(client, accepted.json()["id"], "ready")
        gemini.embed_query.side_effect = GeminiError(code, retryable=code != "invalid_output")
        for path, body, headers in [("/chat", QUESTION, {}), ("/search", {"query": "академический час"}, OPERATOR)]:
            response = client.post(BASE + path, json=body, headers=headers)
            assert_error(response, status, f"gemini_{code}")
            assert response.json()["retryable"] == (code != "invalid_output")
        assert client.get(BASE + "/health").json()["ready_documents"] == 1


def test_bounded_queue_marks_unfinished_jobs_on_shutdown(api, monkeypatch):
    client, gemini, _, guard, rows = api
    overflow_content = b"Distinct approved fixture"
    overflow = {**rows[0], "id": "KB-003", "local_path": "data/raw/KB-003_fixture.txt",
                "sha256": sha256(overflow_content).hexdigest()}
    rows.append(overflow)
    guard.registry.write_text(json.dumps({"sources": rows}), encoding="utf-8")
    monkeypatch.setattr("app.main.IngestionQueue",
                        lambda ingestion: IngestionQueue(ingestion, capacity=1, shutdown_timeout=0.05))

    async def stalled(_):
        await asyncio.Event().wait()

    gemini.summarize_text.side_effect = stalled
    with client:
        active = upload(client, guard, rows[0])
        assert active.status_code == 202
        active_id = active.json()["id"]
        wait_for_document(client, active_id, "processing")
        queued = upload(client, guard, rows[1])
        assert queued.status_code == 202
        queued_id = queued.json()["id"]
        wait_for_document(client, queued_id, "uploaded")
        assert_error(upload(client, guard, overflow, content=overflow_content),
                     503, "ingestion_queue_unavailable")
    with client:
        listing = client.get(BASE + "/documents", headers=OPERATOR).json()
        assert listing["total"] == 2
        assert {row["id"] for row in listing["items"]} == {active_id, queued_id}
        assert {(row["status"], row["error_code"]) for row in listing["items"]} == {("failed", "interrupted")}
        assert client.get(BASE + "/health").json()["ready_documents"] == 0
        assert_nothing_searchable(client)
    gemini.summarize_text.assert_awaited_once()
    gemini.embed_documents.assert_not_awaited()


@pytest.mark.parametrize(("code", "provider_status"), [
    ("rate_limited", 429), ("unavailable", 503), ("timeout", None),
])
def test_ingestion_provider_failure_and_safe_storage_error(api, monkeypatch, code, provider_status):
    client, gemini, _, guard, rows = api
    gemini.summarize_text.side_effect = GeminiError(code, retryable=True, provider_status=provider_status)
    with client:
        accepted = upload(client, guard, rows[0])
        assert accepted.status_code == 202
        row = wait_for_document(client, accepted.json()["id"], "failed")
        assert row["error_code"] == f"gemini_{code}" and row["chunk_count"] == 0
        assert_error(client.get(f"{BASE}/documents/{row['id']}/file"), 403, "original_not_permitted")
        assert client.get(BASE + "/health").json()["ready_documents"] == 0
        assert_nothing_searchable(client)

        def disk_failure(_stream):
            raise OSError("/test-secret-marker/raw")

        monkeypatch.setattr(client.app.state.files, "save", disk_failure)
        assert_error(upload(client, guard, rows[1]), 500, "internal_error")
        assert client.get(BASE + "/documents", headers=OPERATOR).json()["total"] == 1


def test_shutdown_preserves_revision_committed_during_cancellation(api, monkeypatch):
    client, _, documents, guard, rows = api
    monkeypatch.setattr("app.main.IngestionQueue",
                        lambda ingestion: IngestionQueue(ingestion, shutdown_timeout=0.02))
    original_publish = DocumentRepository.publish
    started, release = Event(), Event()

    def stalled_publish(self, *args, **kwargs):
        started.set()
        assert release.wait(5)
        return original_publish(self, *args, **kwargs)

    monkeypatch.setattr(DocumentRepository, "publish", stalled_publish)
    with client:
        accepted = upload(client, guard, rows[0])
        assert accepted.status_code == 202
        assert started.wait(5)
        timer = Timer(0.15, release.set)
        timer.start()
    timer.join()
    document_id = accepted.json()["id"]
    with client:
        assert documents.get(document_id)["status"] == "ready"
        response = client.post(BASE + "/search", json={"query": "академический час"}, headers=OPERATOR)
        assert response.status_code == 200
        assert response.json()["retrieval"]["selected_context"][0]["document_id"] == document_id


def test_http_chat_domain_statuses_and_semantic_error(api):
    client, gemini, _, guard, rows = api
    rows[1]["source_scope"] = "national"
    rows[1]["url"] = "https://old.adilet.zan.kz/rus/second"
    guard.registry.write_text(json.dumps({"sources": rows}), encoding="utf-8")
    other_vector = [0.8, 0.6, *VECTOR[2:]]
    gemini.embed_documents.side_effect = lambda texts: [
        other_vector if rows[1]["title"] in text else VECTOR for text in texts
    ]
    with client:
        for row in rows:
            accepted = upload(client, guard, row)
            assert accepted.status_code == 202
            wait_for_document(client, accepted.json()["id"], "ready")
        for analysis, expected in [
            ("partial", "partial_answer"),
            ("needs_clarification", "clarification_required"),
            ("conflicting", "conflicting_sources"),
        ]:
            mock = stub(status=analysis, missing=("period",))
            gemini.generate_structured.side_effect = mock.generate_structured.side_effect
            response = client.post(BASE + "/chat", json=QUESTION)
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["status"] == expected
            assert bool(body["clarification_question"]) == (expected == "clarification_required")
        gemini.generate_structured.side_effect = stub(judge="unsupported").generate_structured.side_effect
        assert_error(client.post(BASE + "/chat", json=QUESTION), 502, "invalid_model_output")
