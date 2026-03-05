from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "Agentic Job Applier"
    environment: str = Field(default="dev")

    # Database
    database_url: str = Field(
        default="sqlite+aiosqlite:///./jobs.db",
        description="SQLAlchemy DB URL",
    )

    # Telegram
    telegram_bot_token: str | None = None
    telegram_webhook_secret: str | None = None

    # LLM / matching
    llm_provider: str | None = None
    llm_api_key: str | None = None
    llm_model: str = Field(
        default="gpt-4.1-mini",
        description="Default model identifier for the configured LLM provider.",
    )

    # Application behavior
    default_match_threshold: int = 70
    max_applications_per_day: int = 20

    # Scheduler / background searches
    scheduler_enabled: bool = Field(
        default=True,
        description="Enable periodic background job searches.",
    )
    scheduler_search_interval_seconds: int = Field(
        default=15 * 60,
        description="Interval in seconds between background job search runs.",
    )

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

