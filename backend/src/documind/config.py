from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    documind_data_dir: Path = Path("AppData")
    qdrant_url: str = ""
    qdrant_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_generation_model: str = "gemini-2.5-flash"
    min_relevance_score: float = Field(default=0.32, ge=0.0, le=1.0)
    seed_demo: bool = True
    documind_env: Literal["development", "production"] = "development"
    jwt_secret_key: SecretStr = SecretStr("")
    jwt_ttl_minutes: int = Field(default=60, ge=1, le=1440)
    documind_admin_email: str = ""
    documind_admin_password: SecretStr = SecretStr("")
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
