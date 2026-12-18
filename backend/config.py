"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ALLOWED_GEMINI_MODELS: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
)

COUNSELING_TIME_SLOTS: tuple[str, ...] = (
    "10:00 AM",
    "11:30 AM",
    "02:00 PM",
    "03:30 PM",
    "05:00 PM",
)


class Settings(BaseSettings):
    """Runtime configuration resolved from environment and .env files."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MRU AI Admissions Counselor"
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = "gemini-4-hydrogen"
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = 20.0
    demo_mode: bool = False

    admin_token: str = Field(default="", repr=False)

    database_backend: Literal["auto", "sqlite", "supabase"] = "auto"
    sqlite_path: str = str(PROJECT_ROOT / "data" / "mru_voice.db")
    supabase_url: str = ""
    supabase_key: str = Field(default="", repr=False)

    max_history_turns: int = 10
    cors_origins: list[str] = ["http://localhost:8000", "http://127.0.0.1:8000"]

    def resolved_database_backend(self) -> Literal["sqlite", "supabase"]:
        """Return the active storage backend based on settings and credentials."""
        if self.database_backend == "supabase":
            if not (self.supabase_url.strip() and self.supabase_key.strip()):
                raise ValueError("DATABASE_BACKEND=supabase requires SUPABASE_URL and SUPABASE_KEY")
            return "supabase"
        if self.database_backend == "auto" and self.supabase_url.strip() and self.supabase_key.strip():
            return "supabase"
        return "sqlite"

    def resolved_default_model(self) -> str:
        """Return configured Gemini model if supported, else safe default."""
        candidate = self.gemini_model.strip()
        return candidate if candidate in ALLOWED_GEMINI_MODELS else ALLOWED_GEMINI_MODELS[0]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
