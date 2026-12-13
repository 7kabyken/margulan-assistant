import asyncio
import math
from typing import Literal

from pydantic import BaseModel

from app.core.config import Settings
from app.services.gemini import GeminiError, open_gemini

SMOKE_TEXT = "A reading room opens at 9 a.m. on weekdays. Visitors may borrow up to two books."


class SmokeResult(BaseModel):
    status: Literal["ok"]


async def main() -> int:
    stage = "client setup"
    try:
        settings = Settings()
        async with open_gemini(settings) as adapter:
            if adapter is None:
                print("BLOCKED: GEMINI_API_KEY is missing. Configure it in the local .env.")
                return 2

            stage = "model metadata"
            await adapter.verify_models()
            print("PASS: model metadata")

            stage = "generation"
            await adapter.generate_text("Reply with the word OK.")
            print("PASS: generation")

            stage = "structured output"
            await adapter.generate_structured('Return a JSON object with status "ok".', SmokeResult)
            print("PASS: structured output")

            stage = "summarization"
            await adapter.summarize_text(SMOKE_TEXT)
            print("PASS: summarization (validated summary, category and keywords)")

            stage = "document embeddings"
            documents = await adapter.embed_documents([SMOKE_TEXT, "The books are on the second shelf."])
            if len(documents) != 2 or any(not math.isclose(math.hypot(*v), 1.0) for v in documents):
                raise GeminiError("invalid_output")
            print(f"PASS: RETRIEVAL_DOCUMENT (2 vectors, {settings.gemini_embedding_dimensions} dimensions)")

            stage = "query embedding"
            query = await adapter.embed_query("When does the reading room open?")
            if not math.isclose(math.hypot(*query), 1.0):
                raise GeminiError("invalid_output")
            print(f"PASS: RETRIEVAL_QUERY ({settings.gemini_embedding_dimensions} dimensions)")
    except GeminiError as error:
        status = f", Gemini HTTP {error.provider_status}" if error.provider_status is not None else ""
        print(f"FAIL: {stage} ({error.code}{status})")
        return 1
    except Exception as error:
        print(f"FAIL: {stage} ({type(error).__name__})")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
