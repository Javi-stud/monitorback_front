"""FastAPI dependency providers."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request

from .config import Settings, get_settings
from .db import DBConnection, Database
from .repositories import MonitoringRepository
from .services import AgentService


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_db_connection(
    database: Database = Depends(get_database),
) -> Iterator[DBConnection]:
    with database.connection() as conn:
        yield conn


def get_repository(
    conn: DBConnection = Depends(get_db_connection),
    settings: Settings = Depends(get_settings),
) -> MonitoringRepository:
    return MonitoringRepository(
        db=conn,
        disconnection_timeout_seconds=settings.disconnection_timeout_seconds,
    )


def get_agent_service(
    repo: MonitoringRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> AgentService:
    return AgentService(repo=repo, settings=settings)
