"""Shared pytest fixtures for MonitorWatch backend tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Ensure pytest uses isolated in-memory SQLite even when root .env configures MySQL.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.repositories import MonitoringRepository  # noqa: E402
from app.services import AgentService  # noqa: E402


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_name="MonitorWatch Test Server",
        host="127.0.0.1",
        port=8005,
        database_url="sqlite:///:memory:",
        agent_api_key="test-agent-key",
        admin_api_key="",
        heartbeat_interval_seconds=30,
        disconnection_timeout_seconds=90,
        latest_agent_version="1.0.0",
        cors_origins=("*",),
        frontend_dir=ROOT_DIR / "frontend",
    )


@pytest.fixture
def memory_db() -> Database:
    db = Database("sqlite:///:memory:")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def repo_and_service(
    memory_db: Database, test_settings: Settings
) -> tuple[Database, MonitoringRepository, AgentService, Settings]:
    with memory_db.connection() as conn:
        repo = MonitoringRepository(
            db=conn,
            disconnection_timeout_seconds=test_settings.disconnection_timeout_seconds,
        )
        service = AgentService(repo=repo, settings=test_settings)
        yield memory_db, repo, service, test_settings
