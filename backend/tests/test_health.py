import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.core.config import REPO_ROOT, Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPERATOR_TOKEN", raising=False)
    return Settings(
        _env_file=None,
        database_path=tmp_path / "margulan.db",
        qdrant_path=tmp_path / "qdrant",
        documents_path=tmp_path / "raw",
    )


def test_health_initializes_persistent_stores(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "sqlite": "ok",
        "qdrant": "ok",
        "gemini_configured": False,
        "ready_documents": 0,
    }
    assert settings.database_path.is_file()
    assert settings.qdrant_path.is_dir()


def test_health_counts_existing_ready_documents_and_only_reports_key_presence(settings):
    key_marker = "test-only-gemini-marker"
    token_marker = "test-only-operator-marker"
    settings = Settings(
        _env_file=None,
        database_path=settings.database_path,
        qdrant_path=settings.qdrant_path,
        gemini_api_key=key_marker,
        operator_token=token_marker,
    )
    schema = (REPO_ROOT / "contracts/schema.sql").read_text(encoding="utf-8")
    with closing(sqlite3.connect(settings.database_path)) as connection, connection:
        connection.executescript(schema)
        connection.execute(
            """
            INSERT INTO documents (
                id, title, original_filename, storage_key, sha256, format, size_bytes,
                category, processing_authorized, share_original, status, chunk_count,
                index_revision, created_at, updated_at
            ) VALUES ('test-id', 'Test', 'test.txt', 'test.txt', ?, 'txt', 1,
                      'other', 1, 1, 'ready', 1, 'test-revision', 'test', 'test')
            """,
            ("0" * 64,),
        )

    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health")
        openapi = client.get("/openapi.json").json()

    assert response.status_code == 200
    assert response.json()["ready_documents"] == 1
    assert response.json()["gemini_configured"] is True
    for marker in (key_marker, token_marker):
        assert marker not in response.text
        assert marker not in str(openapi)
    documented = openapi["paths"]["/api/v1/health"]["get"]["responses"]
    for code in ("200", "503"):
        assert documented[code]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/Health"
        }


@pytest.mark.parametrize(("path_setting", "dependency"), [
    ("database_path", "sqlite"),
    ("qdrant_path", "qdrant"),
])
def test_unusable_local_dependency_returns_degraded(settings, path_setting, dependency):
    getattr(settings, path_setting).write_text("invalid store", encoding="utf-8")
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()[dependency] == "error"


def test_relative_paths_are_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings(
        _env_file=None, database_path="local/db", qdrant_path="local/index", documents_path="local/raw"
    )
    assert settings.database_path == REPO_ROOT / "local/db"
    assert settings.qdrant_path == REPO_ROOT / "local/index"
    assert settings.documents_path == REPO_ROOT / "local/raw"
