import math
from typing import Literal

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.core.config import Settings

SMOKE_TEXT = "This is a connectivity check."


class SmokeResult(BaseModel):
    status: Literal["ok"]


def main() -> int:
    settings = Settings()
    key = settings.gemini_api_key.get_secret_value().strip()
    if not key:
        print("BLOCKED: GEMINI_API_KEY is missing. Configure it in the local .env.")
        return 2

    stage = "client setup"
    try:
        with genai.Client(
            api_key=key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=round(settings.api_timeout_seconds * 1000)),
        ) as client:
            stage = "generation"
            result = client.models.generate_content(
                model=settings.gemini_generation_model,
                contents="Reply with the word OK.",
            )
            if not (result.text or "").strip():
                raise ValueError("Empty generation")
            print("PASS: generation")

            stage = "structured output"
            result = client.models.generate_content(
                model=settings.gemini_generation_model,
                contents='Return a JSON object with status "ok".',
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=SmokeResult.model_json_schema(),
                ),
            )
            SmokeResult.model_validate_json(result.text or "")
            print("PASS: structured output")

            for task_type in ("RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"):
                stage = task_type
                result = client.models.embed_content(
                    model=settings.gemini_embedding_model,
                    contents=SMOKE_TEXT,
                    config=types.EmbedContentConfig(
                        task_type=task_type,
                        output_dimensionality=settings.gemini_embedding_dimensions,
                    ),
                )
                embeddings = result.embeddings or []
                values = (embeddings[0].values or []) if len(embeddings) == 1 else []
                if (
                    len(values) != settings.gemini_embedding_dimensions
                    or not all(map(math.isfinite, values))
                    or not any(values)
                ):
                    raise ValueError("Invalid embedding")
                print(f"PASS: {task_type} ({len(values)} dimensions)")
    except errors.APIError as error:
        print(f"FAIL: {stage} (Gemini HTTP {error.code})")
        return 1
    except Exception as error:
        print(f"FAIL: {stage} ({type(error).__name__})")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
