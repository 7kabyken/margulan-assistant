import asyncio
import json
import logging
from collections.abc import AsyncIterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256

from qdrant_client import QdrantClient, models

from app.core.config import Settings

logger = logging.getLogger(__name__)
_DISTANCE = models.Distance.COSINE
_FINGERPRINT_KEY = "embedding_fingerprint"


class IncompatibleIndex(RuntimeError):
    pass


def _open_client(settings: Settings) -> QdrantClient:
    name = settings.qdrant_collection
    size = settings.gemini_embedding_dimensions
    space = (settings.gemini_embedding_model, size, _DISTANCE.value)
    fingerprint = sha256(json.dumps(space, separators=(",", ":")).encode()).hexdigest()
    client = QdrantClient(path=str(settings.qdrant_path))
    try:
        if not client.collection_exists(name):
            client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(size=size, distance=_DISTANCE),
                metadata={_FINGERPRINT_KEY: fingerprint},
            )
        config = client.get_collection(name).config
        vector = config.params.vectors
        if (
            not isinstance(vector, models.VectorParams)
            or vector.size != size
            or vector.distance != _DISTANCE
            or (config.metadata or {}).get(_FINGERPRINT_KEY) != fingerprint
        ):
            raise IncompatibleIndex("Qdrant index is incompatible. Reindex into a compatible collection.")
        return client
    except Exception:
        client.close()
        raise


class VectorRepository:
    def __init__(self, client: QdrantClient, executor: ThreadPoolExecutor, collection: str):
        self._client = client
        self._executor = executor
        self._collection = collection

    async def check_health(self) -> None:
        await asyncio.get_running_loop().run_in_executor(
            self._executor, self._client.get_collection, self._collection
        )

    async def upsert(self, points: Sequence[models.PointStruct]) -> None:
        await asyncio.get_running_loop().run_in_executor(
            self._executor, self._client.upsert, self._collection, points
        )

    async def search(
        self, vector: list[float], ready_revisions: Sequence[tuple[str, str]], *, limit: int
    ) -> list[models.ScoredPoint]:
        if not ready_revisions:
            return []
        # Each OR branch must match both fields from the same SQLite row.
        pairs = [
            models.Filter(must=[
                models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)),
                models.FieldCondition(key="index_revision", match=models.MatchValue(value=revision)),
            ])
            for document_id, revision in ready_revisions
        ]
        query = partial(
            self._client.query_points,
            collection_name=self._collection,
            query=vector,
            query_filter=models.Filter(should=pairs),
            limit=limit,
        )
        result = await asyncio.get_running_loop().run_in_executor(self._executor, query)
        return result.points


@asynccontextmanager
async def local_vectors(settings: Settings) -> AsyncIterator[VectorRepository | None]:
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="qdrant-local") as executor:
        try:
            client = await loop.run_in_executor(executor, _open_client, settings)
        except IncompatibleIndex as error:
            logger.error("%s", error)
            yield None
            return
        except Exception as error:
            logger.error("Qdrant Local initialization failed (%s)", type(error).__name__)
            yield None
            return
        try:
            yield VectorRepository(client, executor, settings.qdrant_collection)
        finally:
            await loop.run_in_executor(executor, client.close)
