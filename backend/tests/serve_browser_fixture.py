"""Opt-in browser test server with real storage and a test-only Gemini adapter."""

import argparse
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn

from app.main import create_app
from app.services.gemini import DocumentSummary
from test_rag import VECTOR, make_corpus, stub


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="margulan-browser-") as working:
        settings, _, guard, rows = make_corpus(Path(working))
        gemini = stub()
        gemini.summarize_text.return_value = DocumentSummary(summary="Тестовое резюме", category="academic", keywords=[])
        gemini.embed_documents.side_effect = lambda texts: [VECTOR] * len(texts)

        @asynccontextmanager
        async def open_mock(_settings):
            yield gemini

        with patch("app.main.open_gemini", open_mock):
            app = create_app(settings, registry_root=guard.root)

            @app.get("/api/v1/test-only/browser-fixture")
            async def fixture():
                row = rows[0]
                return {
                    "row": row, "file": (guard.root / row["local_path"]).read_text(encoding="utf-8"),
                }

            uvicorn.run(app, host=args.host, port=8000, workers=1)


if __name__ == "__main__":
    main()
