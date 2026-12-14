import asyncio
import json
import math
import traceback
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from google.genai import errors, types
from pydantic import BaseModel
from qdrant_client import models

from app.core.config import Settings
from app.main import create_app
from app.services import gemini


class ExampleOutput(BaseModel):
    count: int


@pytest.fixture
def sdk_models():
    return SimpleNamespace(get=AsyncMock(), generate_content=AsyncMock(), embed_content=AsyncMock())


@pytest.fixture
def adapter(sdk_models):
    settings = Settings(_env_file=None, gemini_embedding_dimensions=2, api_max_retries=2)
    return gemini.GeminiAdapter(SimpleNamespace(models=sdk_models), settings)


def generation(text: str, reason: str = "STOP") -> types.GenerateContentResponse:
    return types.GenerateContentResponse(candidates=[types.Candidate(
        finish_reason=reason,
        content=types.Content(parts=[types.Part(text=text)]),
    )])


def embedding_response(vectors: list[list[float]]) -> types.EmbedContentResponse:
    return types.EmbedContentResponse(embeddings=[types.ContentEmbedding(values=v) for v in vectors])


def provider_error(status: int, retry_after: str | None = None) -> errors.APIError:
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    response = httpx.Response(status, headers=headers)
    detail = {"error": {"message": "never-log-this-secret-marker"}}
    return errors.APIError(status, detail, response=response)


def test_generation_and_summary_use_separate_instructions(adapter, sdk_models):
    sdk_models.generate_content.side_effect = [
        generation("  OK  "),
        generation('{"summary":"The library opens at nine.","category":"campus_life","keywords":["library"]}'),
    ]
    assert asyncio.run(adapter.generate_text("Prompt", system_instruction="Instruction")) == "OK"
    output = asyncio.run(adapter.summarize_text("The library opens at nine."))
    assert output.category == "campus_life"
    assert output.keywords == ["library"]
    first, second = [call.kwargs for call in sdk_models.generate_content.await_args_list]
    assert first["model"] == "gemini-3.5-flash-lite"
    assert first["config"].system_instruction == "Instruction"
    assert first["config"].tools is None
    assert second["contents"] == "The library opens at nine."
    assert second["config"].response_json_schema == gemini.DocumentSummary.model_json_schema()
    assert second["config"].system_instruction and second["config"].tools is None


def test_structured_output_validates_with_pydantic(adapter, sdk_models):
    sdk_models.generate_content.return_value = generation('{"count":2}')
    assert asyncio.run(adapter.generate_structured("Example", ExampleOutput)) == ExampleOutput(count=2)
    config = sdk_models.generate_content.await_args.kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == ExampleOutput.model_json_schema()


@pytest.mark.parametrize(("payload", "reason"), [
    ('{"count":"2"}', "STOP"), ('{"count":2,"extra":true}', "STOP"),
    ('{"count":2', "STOP"), ('{"count":2}', "MAX_TOKENS"), (" ", "STOP"),
])
def test_invalid_or_incomplete_output_is_not_retried(adapter, sdk_models, payload, reason):
    sdk_models.generate_content.return_value = generation(payload, reason)
    with pytest.raises(gemini.GeminiError, match="invalid_output"):
        asyncio.run(adapter.generate_structured("Example", ExampleOutput))
    assert sdk_models.generate_content.await_count == 1


def test_invalid_provider_json_is_not_retried(adapter, sdk_models):
    sdk_models.generate_content.side_effect = json.JSONDecodeError("Invalid provider response", "<html>", 0)
    with pytest.raises(gemini.GeminiError, match="invalid_output"):
        asyncio.run(adapter.generate_text("Example"))
    sdk_models.generate_content.assert_awaited_once()


def test_models_are_checked_without_fallback(adapter, sdk_models):
    sdk_models.get.side_effect = [types.Model(supported_actions=["generateContent"]), types.Model(supported_actions=["embedContent"])]
    asyncio.run(adapter.verify_models())
    assert [call.kwargs["model"] for call in sdk_models.get.await_args_list] == [
        "gemini-3.5-flash-lite", "gemini-embedding-001",
    ]
    sdk_models.get.side_effect = None
    sdk_models.get.return_value = types.Model(supported_actions=["embedContent"])
    with pytest.raises(gemini.GeminiError, match="model_unavailable"):
        asyncio.run(adapter.verify_models())


def test_batch_order_task_types_and_normalization(adapter, sdk_models):
    async def embed(**kwargs):
        values = [[float(part.parts[0].text), 1.0] for part in kwargs["contents"]]
        return embedding_response(values)

    sdk_models.embed_content.side_effect = embed
    documents = [str(i) for i in range(1, 12)]
    vectors = asyncio.run(adapter.embed_documents(documents))
    query = asyncio.run(adapter.embed_query("12"))
    assert [round(x / y) for x, y in vectors] == list(range(1, 12))
    assert all(math.isclose(math.hypot(*vector), 1.0) for vector in vectors + [query])
    batches = [call.kwargs for call in sdk_models.embed_content.await_args_list]
    assert [len(batch["contents"]) for batch in batches] == [8, 3, 1]
    assert [batch["config"].task_type for batch in batches] == [
        "RETRIEVAL_DOCUMENT", "RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY",
    ]
    assert all(batch["model"] == "gemini-embedding-001" for batch in batches)
    assert all(batch["config"].output_dimensionality == 2 for batch in batches)


@pytest.mark.parametrize("vectors", [[], [[1.0]], [[0.0, 0.0]], [[math.nan, 1.0]], [[math.inf, 1.0]], [[1.0, 1.0]] * 2])
def test_invalid_embeddings_do_not_escape_or_retry(adapter, sdk_models, vectors):
    sdk_models.embed_content.return_value = embedding_response(vectors)
    with pytest.raises(gemini.GeminiError, match="invalid_output"):
        asyncio.run(adapter.embed_query("query"))
    assert sdk_models.embed_content.await_count == 1


def test_oversize_later_batch_is_rejected_before_first_request(adapter, sdk_models):
    with pytest.raises(gemini.GeminiError, match="invalid_input"):
        asyncio.run(adapter.embed_documents(["short"] * 8 + ["ы" * 1001]))
    with pytest.raises(gemini.GeminiError, match="invalid_input"):
        asyncio.run(adapter.embed_query(" "))
    assert asyncio.run(adapter.embed_documents([])) == []
    sdk_models.embed_content.assert_not_awaited()


@pytest.mark.parametrize(("status", "code"), [
    (400, "request_rejected"), (401, "credentials_rejected"), (403, "credentials_rejected"),
    (404, "model_unavailable"),
])
def test_permanent_errors_are_sanitized_and_never_retried(adapter, sdk_models, status, code, caplog):
    prompt = "private-prompt-marker"
    sdk_models.generate_content.side_effect = provider_error(status)
    with pytest.raises(gemini.GeminiError, match=code) as failure:
        asyncio.run(adapter.generate_text(prompt))
    assert failure.value.provider_status == status and not failure.value.retryable
    output = "".join(traceback.format_exception(failure.value)) + caplog.text
    assert "never-log-this-secret-marker" not in output
    assert "private-prompt-marker" not in output
    sdk_models.generate_content.assert_awaited_once()


def test_transient_errors_respect_retry_after_and_back_off(adapter, sdk_models, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(gemini.asyncio, "sleep", sleep)
    sdk_models.generate_content.side_effect = [provider_error(429, "2"), provider_error(503), generation("OK")]
    assert asyncio.run(adapter.generate_text("Prompt")) == "OK"
    assert [c.args[0] for c in sleep.await_args_list] == [2.0, 0.5]
    assert sdk_models.generate_content.await_count == 3


def test_transient_errors_stop_at_retry_limit(adapter, sdk_models, monkeypatch):
    monkeypatch.setattr(gemini.asyncio, "sleep", AsyncMock())
    sdk_models.generate_content.side_effect = httpx.ConnectError("do not expose transport details")
    with pytest.raises(gemini.GeminiError, match="unavailable") as failure:
        asyncio.run(adapter.generate_text("Prompt"))
    assert failure.value.retryable
    assert sdk_models.generate_content.await_count == 3


def test_retry_after_beyond_budget_and_hanging_request(sdk_models):
    settings = Settings(_env_file=None, api_timeout_seconds=0.03)
    adapter = gemini.GeminiAdapter(SimpleNamespace(models=sdk_models), settings)
    sdk_models.generate_content.side_effect = provider_error(429, "60")
    with pytest.raises(gemini.GeminiError, match="rate_limited"):
        asyncio.run(adapter.generate_text("Prompt"))
    sdk_models.generate_content.assert_awaited_once()

    async def wait_forever(**_):
        await asyncio.Event().wait()

    sdk_models.generate_content.reset_mock()
    sdk_models.generate_content.side_effect = wait_forever
    with pytest.raises(gemini.GeminiError, match="timeout"):
        asyncio.run(adapter.generate_text("Prompt"))
    sdk_models.generate_content.assert_awaited_once()


def test_retry_after_accepts_http_date_and_ignores_malformed_values(adapter, sdk_models, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    sleep = AsyncMock()
    monkeypatch.setattr(gemini.asyncio, "sleep", sleep)
    retry_date = format_datetime(datetime.now(UTC) + timedelta(seconds=5), usegmt=True)
    sdk_models.generate_content.side_effect = [
        provider_error(503, retry_date), provider_error(429, "invalid"), generation("OK"),
    ]
    assert asyncio.run(adapter.generate_text("Prompt")) == "OK"
    first, second = [call.args[0] for call in sleep.await_args_list]
    assert 3 < first <= 5
    assert second == 0.5


def test_no_key_does_not_construct_sdk(monkeypatch):
    constructor = Mock(side_effect=AssertionError("SDK must not be called without a key"))
    monkeypatch.setattr(gemini.genai, "Client", constructor)

    async def exercise():
        async with gemini.open_gemini(Settings(_env_file=None, gemini_api_key=" ")) as service:
            assert service is None

    asyncio.run(exercise())
    constructor.assert_not_called()


def test_sdk_wire_contract_and_m2_lifespan(tmp_path, monkeypatch, caplog):
    requests = []
    closed = []
    client_constructor = gemini.genai.Client

    def fake_endpoint(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append((request, payload))
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path == "/v1beta/models/gemini-embedding-001:batchEmbedContents"
        assert "sdk-unit-test-key" not in str(request.url)
        assert request.headers["x-goog-api-key"] == "sdk-unit-test-key"
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"message": "test quota"}})
        return httpx.Response(200, json={"embeddings": [
            {"values": [3.0, 4.0, *([0.0] * 766)]} for _ in payload["requests"]
        ]})

    class TrackedTransport(httpx.MockTransport):
        async def aclose(self):
            closed.append(True)

    transport = TrackedTransport(fake_endpoint)

    def fake_sdk(**kwargs):
        options = kwargs["http_options"]
        assert options.retry_options.attempts == 1
        options.httpx_async_client = mock_httpx
        return client_constructor(**kwargs)

    monkeypatch.setattr(gemini.genai, "Client", Mock(side_effect=fake_sdk))
    settings = Settings(
        _env_file=None,
        gemini_api_key="sdk-unit-test-key",
        gemini_embedding_dimensions=768,
        database_path=tmp_path / "margulan.db",
        qdrant_path=tmp_path / "index",
        documents_path=tmp_path / "raw",
    )
    mock_httpx = httpx.AsyncClient(transport=transport)

    async def exercise():
        async with mock_httpx:
            app = create_app(settings)
            async with app.router.lifespan_context(app):
                assert app.state.documents.ready_count() == 0
                service = app.state.gemini
                first, _ = await service.embed_documents(["Document A", "Document B"])
                document_id = str(uuid4())
                await app.state.vectors.upsert([models.PointStruct(
                    id=str(uuid4()), vector=first,
                    payload={"document_id": document_id, "index_revision": "unit-test"},
                )])
                query = await service.embed_query("Test query")
                result = await app.state.vectors.search(query, [(document_id, "unit-test")], limit=1)
                assert len(result) == 1 and result[0].score == pytest.approx(1.0)
            assert app.state.gemini is None

    with caplog.at_level("DEBUG"):
        asyncio.run(exercise())
    gemini.genai.Client.assert_called_once()
    assert closed == [True]
    assert "sdk-unit-test-key" not in caplog.text
    assert [len(payload["requests"]) for _, payload in requests] == [2, 2, 1]
    assert requests[0][1] == requests[1][1]
    assert [row["taskType"] for _, payload in requests for row in payload["requests"]] == [
        "RETRIEVAL_DOCUMENT", "RETRIEVAL_DOCUMENT", "RETRIEVAL_DOCUMENT", "RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY",
    ]
    assert all(row["outputDimensionality"] == 768 for _, payload in requests for row in payload["requests"])
