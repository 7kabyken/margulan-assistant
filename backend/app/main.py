import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import open_qdrant, router
from app.core.config import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="qdrant-local") as executor:
            app.state.qdrant_executor = executor
            client = await loop.run_in_executor(executor, open_qdrant, settings.qdrant_path)
            app.state.qdrant = client
            try:
                yield
            finally:
                if client is not None:
                    await loop.run_in_executor(executor, client.close)

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.settings = settings
    app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
