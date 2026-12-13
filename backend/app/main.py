import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router
from app.core.auth import OperatorUnauthorized, operator_error
from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository
from app.repositories.files import FileStore
from app.repositories.vectors import local_vectors
from app.services.admission import AdmissionGuard
from app.services.gemini import open_gemini
from app.services.ingestion import recover_ingestion
from app.services.rag import RAGService
from app.services.retrieval import Retrieval

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        documents = DocumentRepository(settings.database_path)
        try:
            await asyncio.to_thread(documents.initialize)
        except (OSError, sqlite3.Error, RuntimeError) as error:
            logger.error("SQLite initialization failed (%s)", type(error).__name__)
            documents = None
        app.state.documents = documents
        app.state.files = FileStore(settings.documents_path, settings.max_upload_size_mb * 1024**2)
        async with local_vectors(settings) as vectors, open_gemini(settings) as gemini:
            app.state.vectors = vectors
            app.state.gemini = gemini
            app.state.rag = None
            guard = AdmissionGuard(REPO_ROOT, settings.max_upload_size_mb * 1024**2)
            try:
                if documents is not None and vectors is not None and not await recover_ingestion(
                    documents, vectors, settings, guard,
                ):
                    logger.error("Managed ingestion is unavailable until the source registry can be read")
                    app.state.vectors = None
                if documents is not None and app.state.vectors is not None:
                    app.state.rag = RAGService(settings, Retrieval(settings, documents, vectors, guard), gemini)
                yield
            finally:
                app.state.rag = None
                app.state.gemini = None

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.settings = settings
    app.add_exception_handler(OperatorUnauthorized, operator_error)
    app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
