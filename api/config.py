"""API configuration via environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings


class APISettings(BaseSettings):
    """API configuration loaded from environment variables."""

    app_name: str = "GetAJob API"
    debug: bool = False
    db_path: str = "data/automation_platform.db"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    host: str = "0.0.0.0"
    port: int = 8000

    model_config = {"env_prefix": "GETAJOB_"}


settings = APISettings()
