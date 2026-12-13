from pathlib import Path
from typing import Annotated

from pydantic import Field, PositiveInt, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
MAX_UPLOAD_SIZE_MB = 20


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "Margulan Assistant"
    gemini_api_key: SecretStr = SecretStr("")
    operator_token: SecretStr = SecretStr("")
    gemini_generation_model: NonBlank = "gemini-3.5-flash-lite"
    gemini_embedding_model: NonBlank = "gemini-embedding-001"
    gemini_embedding_dimensions: PositiveInt = 768
    api_timeout_seconds: float = Field(default=30, gt=0, allow_inf_nan=False)
    api_max_retries: int = Field(default=2, ge=0, le=5)
    database_path: Path = Path("data/margulan.db")
    qdrant_path: Path = Path("data/qdrant")
    qdrant_collection: NonBlank = "margulan_chunks"
    documents_path: Path = Path("data/raw")
    processed_path: Path = Path("data/processed")
    max_upload_size_mb: int = Field(default=MAX_UPLOAD_SIZE_MB, gt=0, le=MAX_UPLOAD_SIZE_MB)
    chunk_size: PositiveInt = 500
    chunk_max_size: PositiveInt = Field(default=800, le=800)
    chunk_overlap: int = Field(default=80, ge=0, le=80)

    @field_validator("database_path", "qdrant_path", "documents_path", "processed_path")
    @classmethod
    def resolve_data_path(cls, path: Path) -> Path:
        return (REPO_ROOT / path).resolve()
