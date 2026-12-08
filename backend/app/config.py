"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Centralized backend settings; secrets stay server-side only."""

    app_name: str = "Analytix AI"
    environment: str = "development"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    database_path: str = str(BACKEND_ROOT / "data" / "analytix.db")
    upload_dir: str = str(BACKEND_ROOT / "data" / "uploads")
    reports_dir: str = str(BACKEND_ROOT / "data" / "reports")
    max_upload_mb: int = 25

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def gemini_configured(self) -> bool:
        """Return whether a non-placeholder Gemini API key is configured."""
        key = self.gemini_api_key.strip()
        return bool(key) and key != "your_gemini_api_key_here"

    @property
    def resolved_db_path(self) -> Path:
        """Resolve database path relative to backend root if not absolute."""
        path = Path(self.database_path)
        return path if path.is_absolute() else BACKEND_ROOT / path

    @property
    def resolved_upload_dir(self) -> Path:
        """Resolve upload directory relative to backend root if not absolute."""
        path = Path(self.upload_dir)
        return path if path.is_absolute() else BACKEND_ROOT / path

    @property
    def resolved_reports_dir(self) -> Path:
        """Resolve generated reports directory relative to backend root if not absolute."""
        path = Path(self.reports_dir)
        return path if path.is_absolute() else BACKEND_ROOT / path


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
