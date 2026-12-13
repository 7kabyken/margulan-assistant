import asyncio
import logging
import sqlite3
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, NonNegativeInt

from app.repositories.documents import DocumentRepository
from app.repositories.vectors import VectorRepository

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


async def check_sqlite(documents: DocumentRepository | None) -> tuple[DependencyStatus, int]:
    if documents is None:
        return "error", 0
    try:
        return "ok", await asyncio.to_thread(documents.ready_count)
    except (OSError, sqlite3.Error) as error:
        logger.warning("SQLite health check failed (%s)", type(error).__name__)
        return "error", 0


async def check_qdrant(vectors: VectorRepository | None) -> DependencyStatus:
    if vectors is None:
        return "error"
    try:
        await vectors.check_health()
        return "ok"
    except Exception as error:
        logger.warning("Qdrant Local health check failed (%s)", type(error).__name__)
        return "error"


@router.get("/health", response_model=Health, responses={503: {"model": Health}}, operation_id="health")
async def health(request: Request, response: Response) -> Health:
    settings = request.app.state.settings
    (sqlite_status, ready_documents), qdrant_status = await asyncio.gather(
        check_sqlite(request.app.state.documents), check_qdrant(request.app.state.vectors)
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
