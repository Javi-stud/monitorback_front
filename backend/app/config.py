"""Configuration loader for MonitorWatch Server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load root .env when present (no-op if environment variables are already set)
_ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT_DIR / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the MonitorWatch backend."""

    app_name: str
    host: str
    port: int
    database_url: str
    agent_api_key: str
    admin_api_key: str
    heartbeat_interval_seconds: int
    disconnection_timeout_seconds: int
    latest_agent_version: str
    cors_origins: tuple[str, ...]
    frontend_dir: Path


def _parse_cors_origins(raw: str) -> tuple[str, ...]:
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return tuple(items) if items else ("*",)


def get_settings() -> Settings:
    """Build settings from environment variables."""
    default_frontend = _ROOT_DIR / "frontend"
    return Settings(
        app_name=os.getenv("APP_NAME", "MonitorWatch Central Server"),
        host=os.getenv("SERVER_HOST", "0.0.0.0"),
        port=int(os.getenv("SERVER_PORT", "8005")),
        database_url=os.getenv(
            "DATABASE_URL",
            "mysql+pymysql://monitorwatch:monitorwatch_pass@127.0.0.1:3306/monitorwatch",
        ),
        agent_api_key=os.getenv("AGENT_API_KEY", "dev-monitorwatch-agent-key"),
        admin_api_key=os.getenv("ADMIN_API_KEY", ""),
        heartbeat_interval_seconds=max(5, int(os.getenv("HEARTBEAT_INTERVAL_SECONDS", "30"))),
        disconnection_timeout_seconds=max(
            15, int(os.getenv("DISCONNECTION_TIMEOUT_SECONDS", "90"))
        ),
        latest_agent_version=os.getenv("LATEST_AGENT_VERSION", "1.0.0"),
        cors_origins=_parse_cors_origins(os.getenv("CORS_ORIGINS", "*")),
        frontend_dir=Path(os.getenv("FRONTEND_DIR", str(default_frontend))),
    )
