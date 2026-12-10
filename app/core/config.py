from functools import lru_cache
from pathlib import Path
from typing import List, Union

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    APP_NAME: str = "XLYTICS"
    APP_VERSION: str = "2.0.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    UPLOAD_DIR: Path = BASE_DIR / "uploads"
    STATIC_DIR: Path = BASE_DIR / "static"
    TEMPLATES_DIR: Path = BASE_DIR / "templates"
    DEMO_DIR: Path = BASE_DIR / "demo_datasets"
    TEMP_DIR: Path = BASE_DIR / "temp"
    REPORTS_DIR: Path = BASE_DIR / "generated_reports"

    STORAGE_BACKEND: str = "local"
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "xlytics-datasets"
    STORAGE_TIMEOUT_SECONDS: float = 15.0

    MAX_UPLOAD_SIZE_MB: int = 25

    ALLOWED_ORIGINS: Union[List[str], str] = [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_FALLBACK_MODEL: str = "openai/gpt-oss-120b"
    OLLAMA_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2"

    DATABASE_URL: str = ""
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_ECHO: bool = False

    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    AUTH_RATE_LIMIT_MAX_ATTEMPTS: int = 10
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = 60

    REDIS_URL: str = ""
    REDIS_SOCKET_TIMEOUT: float = 2.0
    REDIS_CONNECT_TIMEOUT: float = 2.0
    REDIS_MAX_CONNECTIONS: int = 10
    CACHE_DEFAULT_TTL_SECONDS: int = 900
    CACHE_CHARTS_TTL_SECONDS: int = 1800
    CACHE_DEMO_TTL_SECONDS: int = 3600
    RATE_LIMIT_CHAT_MAX: int = 20
    RATE_LIMIT_CHAT_WINDOW: int = 60
    RATE_LIMIT_ANALYTICS_MAX: int = 60
    RATE_LIMIT_ANALYTICS_WINDOW: int = 60
    RATE_LIMIT_TRUST_PROXY_HEADERS: bool = False
    JOBS_STREAM_KEY: str = "xlytics:jobs:stream"
    JOBS_GROUP_NAME: str = "xlytics-workers"
    JOBS_MAX_RETRIES: int = 3
    JOBS_TTL_SECONDS: int = 86400

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: Union[List[str], str]) -> List[str]:
        """Parse comma-separated origins from environment variables into a clean list."""
        if isinstance(value, str):
            origins = [origin.strip() for origin in value.split(",") if origin.strip()]
            return [o for o in origins if o != "*"]
        if isinstance(value, list):
            return [str(o).strip() for o in value if str(o).strip() and str(o).strip() != "*"]
        return ["http://127.0.0.1:8000", "http://localhost:8000"]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def ollama_base_url(self) -> str:
        return self.OLLAMA_URL.rstrip("/")

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize postgres:// or postgresql:// URLs to use the psycopg 3 driver."""
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://"):]
        if url.startswith("postgresql://") and "+psycopg" not in url.split("://", 1)[0]:
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        return url


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
