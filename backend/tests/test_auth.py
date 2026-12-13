from uuid import UUID

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.core.auth import OPERATOR_HEADER, require_operator
from app.core.config import Settings
from app.main import create_app


@pytest.mark.parametrize(("configured", "sent", "expected"), [
    ("secret-marker", ["secret-marker"], 204),
    ("secret-marker", [], 401),
    ("secret-marker", ["incorrect"], 401),
    ("secret-marker", ["secret-marker", "incorrect"], 401),
    ("", ["secret-marker"], 401),
    (" ", [], 401),
])
def test_operator_dependency(tmp_path, configured, sent, expected):
    app = create_app(Settings(
        _env_file=None,
        operator_token=configured,
        database_path=tmp_path / "margulan.db",
        qdrant_path=tmp_path / "index",
        documents_path=tmp_path / "raw",
    ))

    @app.get("/test/operator", dependencies=[Depends(require_operator)], status_code=204)
    async def test_operator_route():
        pass

    with TestClient(app) as client:
        response = client.get("/test/operator", headers=[(OPERATOR_HEADER, token) for token in sent])
        assert client.get("/api/v1/health").status_code == 200

    assert response.status_code == expected
    if expected == 401:
        error = response.json()
        assert UUID(error["request_id"]).version == 4
        assert set(error) == {"request_id", "code", "message", "retryable"}
        assert error["code"] == "operator_unauthorized"
        assert error["retryable"] is False
        assert "secret-marker" not in response.text
