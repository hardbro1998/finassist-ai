from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = "REPLACE_WITH_GEMINI_API_KEY"
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "models/gemini-embedding-001"
    prompt_version: str = "v1"

    db_user: str = "finassist"
    db_password: str = "REPLACE_WITH_APP_DB_PASSWORD"
    db_dsn: str = "localhost:1521/FREEPDB1"

    api_url: str = "http://localhost:8000"
    max_upload_mb: int = 5
    retrieval_k: int = 4


@lru_cache
def get_settings() -> Settings:
    return Settings()
