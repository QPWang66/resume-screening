from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    PROJECT_NAME: str = "Resume Screener"
    VERSION: str = "2.0.0"
    API_PREFIX: str = "/api"
    
    # Database
    DATABASE_URL: str = "sqlite:///../data/resume_screener.db"
    UPLOAD_DIR: str = "../data/uploads"
    MAX_UPLOAD_MB: int = 20
    
    # LLM
    ANTHROPIC_API_KEY: Optional[str] = None
    LLM_PROVIDER: str = "anthropic"
    LLM_BASE_URL: Optional[str] = "http://localhost:11434/v1"
    LLM_MODEL: str = "claude-sonnet-5-5"
    SCORING_CONCURRENCY: int = 5

    # Optional model prices, USD per 1M tokens. Unset input/output -> UI shows token counts only.
    LLM_PRICE_INPUT_PER_MTOK: Optional[float] = None
    LLM_PRICE_OUTPUT_PER_MTOK: Optional[float] = None
    LLM_PRICE_CACHE_WRITE_PER_MTOK: Optional[float] = None
    LLM_PRICE_CACHE_READ_PER_MTOK: Optional[float] = None

    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

settings = Settings()
