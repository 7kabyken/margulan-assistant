"""Operator-only local ingestion and persistence checks for registry sources."""
import argparse
import asyncio
import json
import math

from app.core.config import REPO_ROOT, Settings
from app.repositories.documents import DocumentRepository
from app.repositories.files import FileStore
from app.repositories.vectors import local_vectors
from app.services.admission import AdmissionError, AdmissionGuard
from app.services.gemini import open_gemini
from app.services.ingestion import GeminiRequests, Ingestion, IngestionError, recover_ingestion


async def run(args: argparse.Namespace) -> int:
    settings = Settings()
    max_bytes = settings.max_upload_size_mb * 1024**2
    guard = AdmissionGuard(REPO_ROOT, max_bytes)
    selected = [await asyncio.to_thread(guard.admit, source_id) for source_id in args.source_ids]
    if args.command == "run" and not settings.gemini_api_key.get_secret_value().strip():
        raise IngestionError("gemini_not_configured")
    documents = DocumentRepository(settings.database_path)
    files = FileStore(settings.documents_path, max_bytes)
    async with local_vectors(settings) as vectors:
        if vectors is None:
            raise IngestionError("qdrant_unavailable_or_owned")
        await asyncio.to_thread(documents.initialize)
        if not await recover_ingestion(documents, vectors, settings, guard):
            raise IngestionError("source_registry_unavailable")
        if args.command == "verify":
            ingestion = Ingestion(settings, documents, files, vectors, None)
            for admitted in selected:
                stats = await ingestion.verify(admitted)
                print(json.dumps({"operation": "verify", **stats}, ensure_ascii=False), flush=True)
            print(json.dumps({"operation": "collection", "points": await vectors.count_all(),
                              "active_revisions": len(await asyncio.to_thread(documents.ready_revisions))}), flush=True)
            return 0

        requests = GeminiRequests(interval=args.api_interval)
        async with open_gemini(settings, event_hooks=requests.hooks) as adapter:
            ingestion = Ingestion(settings, documents, files, vectors, adapter, requests, guard=guard)
            for admitted in selected:
                stats = await ingestion.ingest(admitted)
                if stats["sqlite_status"] != "ready":
                    print(json.dumps({"operation": "run", **stats}, ensure_ascii=False), flush=True)
                    return 1
                verified = await ingestion.verify(admitted)
                await asyncio.to_thread(guard.mark_indexed, admitted.source)
                print(json.dumps({"operation": "run", **stats, "verified_points": verified["verified_points"]},
                                 ensure_ascii=False), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("run", help="ingest admitted IDs sequentially and verify each result")
    ingest.add_argument("source_ids", nargs="+")
    ingest.add_argument("--api-interval", type=float, default=4.0, help="minimum seconds between Gemini requests")
    verify = commands.add_parser("verify", help="verify persisted vectors and source files without Gemini")
    verify.add_argument("source_ids", nargs="+")
    args = parser.parse_args()
    if args.command == "run" and (not math.isfinite(args.api_interval) or args.api_interval < 0):
        parser.error("--api-interval must be finite and nonnegative")
    try:
        return asyncio.run(run(args))
    except (AdmissionError, IngestionError) as error:
        print(json.dumps({"error": str(error)}), flush=True)
    except KeyboardInterrupt:
        print(json.dumps({"error": "interrupted"}), flush=True)
    except Exception as error:
        print(json.dumps({"error": "ingestion_failed", "kind": type(error).__name__}), flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
