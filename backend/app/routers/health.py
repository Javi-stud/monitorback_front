"""Health check router used by MonitorWatch agents and container probes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from ..db import Database, format_iso_utc, utc_now
from ..deps import get_database
from ..schemas import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(
    response: Response,
    database: Database = Depends(get_database),
) -> HealthResponse:
    db_ok = database.ping()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database="ok" if db_ok else "unavailable",
        timestamp=format_iso_utc(utc_now()) or "",
    )
