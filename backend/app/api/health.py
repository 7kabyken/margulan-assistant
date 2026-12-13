import asyncio
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, NonNegativeInt
from qdrant_client import QdrantClient

logger = logging.getLogger(__name__)
router = APIRouter()
DependencyStatus = Literal["ok", "error"]


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded"]
    sqlite: DependencyStatus
    qdrant: DependencyStatus
    gemini_configured: bool
    ready_documents: NonNegativeInt


def check_sqlite(path: Path) -> tuple[DependencyStatus, int]:
    try:
        if not path.exists():
            with closing(sqlite3.connect(":memory:")) as connection:
                connection.execute("SELECT 1").fetchone()
            return "ok", 0

        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
            row = connection.execute(
                "SELECT count(*) FROM documents WHERE status = 'ready' AND processing_authorized = 1"
            ).fetchone()
            return "ok", row[0]
    except (OSError, sqlite3.Error) as error:
        logger.warning("SQLite health check failed (%s)", type(error).__name__)
        return "error", 0


def open_qdrant(path: Path) -> QdrantClient | None:
    try:
        if path.exists():
            return QdrantClient(path=str(path))
        return QdrantClient(":memory:")
    except Exception as error:
        logger.warning("Qdrant Local initialization failed (%s)", type(error).__name__)
        return None


def check_qdrant(client: QdrantClient | None) -> DependencyStatus:
    if client is None:
        return "error"
    try:
        client.get_collections()
        return "ok"
    except Exception as error:
        logger.warning("Qdrant Local health check failed (%s)", type(error).__name__)
        return "error"


@router.get("/health", response_model=Health, responses={503: {"model": Health}}, operation_id="health")
async def health(request: Request, response: Response) -> Health:
    settings = request.app.state.settings
    loop = asyncio.get_running_loop()
    (sqlite_status, ready_documents), qdrant_status = await asyncio.gather(
        asyncio.to_thread(check_sqlite, settings.database_path),
        loop.run_in_executor(
            request.app.state.qdrant_executor, check_qdrant, request.app.state.qdrant
        ),
    )
    degraded = sqlite_status == "error" or qdrant_status == "error"
    if degraded:
        response.status_code = 503
    return Health(
        status="degraded" if degraded else "ok",
        sqlite=sqlite_status,
        qdrant=qdrant_status,
        gemini_configured=bool(settings.gemini_api_key.get_secret_value().strip()),
        ready_documents=ready_documents,
    )
