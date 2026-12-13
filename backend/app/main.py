import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from app.api import documents as documents_api, health, rag
from app.api.errors import install_error_handlers
from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository
from app.repositories.files import FileStore
from app.repositories.vectors import local_vectors
from app.schemas.api import Upload
from app.services.admission import AdmissionGuard
from app.services.gemini import open_gemini
from app.services.ingestion import Ingestion, recover_ingestion
from app.services.ingestion_queue import IngestionQueue
from app.services.rag import RAGService
from app.services.retrieval import Retrieval

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, *, registry_root: Path = REPO_ROOT) -> FastAPI:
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
        app.state.guard = AdmissionGuard(registry_root, app.state.files.max_bytes)
        app.state.delete_lock = asyncio.Lock()
        async with local_vectors(settings) as vectors, open_gemini(settings) as gemini:
            app.state.vectors = vectors
            app.state.gemini = gemini
            app.state.rag = None
            app.state.retrieval = None
            app.state.ingestion = None
            app.state.ingestion_queue = None
            guard = app.state.guard
            try:
                if documents is not None and vectors is not None and not await recover_ingestion(
                    documents, vectors, settings, guard,
                ):
                    logger.error("Managed ingestion is unavailable until the source registry can be read")
                    app.state.vectors = None
                if documents is not None and app.state.vectors is not None:
                    retrieval = Retrieval(settings, documents, vectors, guard)
                    ingestion = Ingestion(settings, documents, app.state.files, vectors, gemini, guard=guard)
                    for row in await asyncio.to_thread(documents.deleting):
                        try:
                            await ingestion.remove_marked(row["id"], row["storage_key"])
                        except Exception as error:
                            logger.warning("Document deletion recovery deferred (%s)", type(error).__name__)
                    app.state.retrieval = retrieval
                    app.state.rag = RAGService(settings, retrieval, gemini)
                    app.state.ingestion = ingestion
                    if gemini is not None:
                        app.state.ingestion_queue = IngestionQueue(ingestion)
                yield
            finally:
                if app.state.ingestion_queue is not None:
                    await app.state.ingestion_queue.close()
                app.state.rag = None
                app.state.retrieval = None
                app.state.ingestion = None
                app.state.ingestion_queue = None
                app.state.gemini = None

    app = FastAPI(title=settings.app_name, version="1.0.0-draft", lifespan=lifespan)
    app.state.settings = settings
    install_error_handlers(app)
    for router in (health.router, rag.router, documents_api.router):
        app.include_router(router, prefix="/api/v1")

    generated_openapi = app.openapi

    def openapi():
        schema = generated_openapi()
        # Upload is streamed after auth with limits before parsing. Publish its multipart model explicitly.
        upload = Upload.model_json_schema()
        for field in upload["properties"].values():
            if field.get("default") is None:
                field.pop("default", None)
        upload["properties"]["file"] = {"type": "string", "format": "binary"}
        schema["components"]["schemas"]["Upload"] = upload
        return schema

    app.openapi = openapi
    return app


app = create_app()
