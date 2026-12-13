from pathlib import Path

from pydantic import PositiveFloat, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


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
    gemini_generation_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_embedding_dimensions: PositiveInt = 768
    api_timeout_seconds: PositiveFloat = 30
    database_path: Path = Path("data/margulan.db")
    qdrant_path: Path = Path("data/qdrant")

    @field_validator("database_path", "qdrant_path")
    @classmethod
    def resolve_data_path(cls, path: Path) -> Path:
        return (REPO_ROOT / path).resolve()
