import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Resume Screener"
    VERSION: str = "2.0.0"
    API_PREFIX: str = "/api"

    # Database
    DATABASE_URL: str = "sqlite:///../data/resume_screener.db"
    UPLOAD_DIR: str = "../data/uploads"
    MAX_UPLOAD_MB: int = 20

    # LLM
    ANTHROPIC_API_KEY: str | None = None
    LLM_PROVIDER: str = "anthropic"
    LLM_BASE_URL: str | None = "http://localhost:11434/v1"
    LLM_MODEL: str = "claude-sonnet-5-5"
    SCORING_CONCURRENCY: int = 5
    LLM_TIMEOUT_SECONDS: float = 120
    LLM_MAX_RETRIES: int = 3
    JOB_MAX_ATTEMPTS: int = 3

    # Logging
    LOG_LEVEL: str = "INFO"

    # Optional model prices, USD per 1M tokens. Unset input/output -> UI shows token counts only.
    LLM_PRICE_INPUT_PER_MTOK: float | None = None
    LLM_PRICE_OUTPUT_PER_MTOK: float | None = None
    LLM_PRICE_CACHE_WRITE_PER_MTOK: float | None = None
    LLM_PRICE_CACHE_READ_PER_MTOK: float | None = None

    # The env file is read relative to the working directory. RESUME_SCREENER_ENV_FILE names
    # another one; the test suite points it at a file that doesn't exist, so a developer's .env
    # (and its API key) never reaches a test.
    model_config = SettingsConfigDict(
        env_file=os.environ.get("RESUME_SCREENER_ENV_FILE", ".env"), env_file_encoding="utf-8"
    )
