"""Dashboard and reporting REST APIs for the MonitorWatch admin UI."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from ..auth import verify_admin_access
from ..db import parse_utc_datetime
from ..deps import get_repository
from ..repositories import MonitoringRepository
from ..schemas import (
    ActivityReportOut,
    ComputerDetailOut,
    DashboardSummaryOut,
    PaginatedResponse,
)

router = APIRouter(
    prefix="/api",
    tags=["dashboard"],
    dependencies=[Depends(verify_admin_access)],
)


def _parse_optional_date(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        # Support YYYY-MM-DD date inputs cleanly
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            suffix = "T23:59:59.999999Z" if end_of_day else "T00:00:00Z"
            return parse_utc_datetime(text + suffix)
        return parse_utc_datetime(text)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid date/datetime format: {raw}",
        ) from exc


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
def get_dashboard_summary(
    repo: MonitoringRepository = Depends(get_repository),
) -> DashboardSummaryOut:
    data = repo.get_dashboard_summary()
    return DashboardSummaryOut(**data)


@router.get("/computers", response_model=PaginatedResponse)
def list_computers(
    search: str | None = Query(default=None),
    computer_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: MonitoringRepository = Depends(get_repository),
) -> PaginatedResponse:
    items, total = repo.list_computers(
        search=search,
        status=computer_status,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/computers/{computer_id}", response_model=ComputerDetailOut)
def get_computer_detail(
    computer_id: int,
    repo: MonitoringRepository = Depends(get_repository),
) -> ComputerDetailOut:
    detail = repo.get_computer_detail(computer_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Computer {computer_id} not found.",
        )
    return ComputerDetailOut(**detail)


@router.get("/software", response_model=PaginatedResponse)
def list_software(
    search: str | None = Query(default=None),
    computer_id: int | None = Query(default=None),
    install_status: Literal["installed", "uninstalled", "all"] = Query(
        default="all", alias="status"
    ),
    username: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: MonitoringRepository = Depends(get_repository),
) -> PaginatedResponse:
    items, total = repo.list_software(
        search=search,
        computer_id=computer_id,
        status=install_status,
        username=username,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/files", response_model=PaginatedResponse)
def list_files(
    search: str | None = Query(default=None),
    computer_id: int | None = Query(default=None),
    extension: str | None = Query(default=None),
    username: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: MonitoringRepository = Depends(get_repository),
) -> PaginatedResponse:
    items, total = repo.list_files(
        search=search,
        computer_id=computer_id,
        extension=extension,
        username=username,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to, end_of_day=True),
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/events", response_model=PaginatedResponse)
def list_events(
    search: str | None = Query(default=None),
    computer_id: int | None = Query(default=None),
    event_type: str | None = Query(default=None),
    username: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: MonitoringRepository = Depends(get_repository),
) -> PaginatedResponse:
    items, total = repo.list_events(
        search=search,
        computer_id=computer_id,
        event_type=event_type,
        username=username,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to, end_of_day=True),
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/sessions", response_model=PaginatedResponse)
def list_sessions(
    search: str | None = Query(default=None),
    computer_id: int | None = Query(default=None),
    active_only: bool = Query(default=False),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repo: MonitoringRepository = Depends(get_repository),
) -> PaginatedResponse:
    items, total = repo.list_sessions(
        search=search,
        computer_id=computer_id,
        active_only=active_only,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to, end_of_day=True),
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/reports/activity")
def get_activity_report(
    computer_id: int | None = Query(default=None),
    event_type: str | None = Query(default=None),
    username: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    export_format: Literal["json", "csv"] = Query(default="json", alias="format"),
    repo: MonitoringRepository = Depends(get_repository),
):
    report = repo.build_activity_report(
        computer_id=computer_id,
        event_type=event_type,
        username=username,
        date_from=_parse_optional_date(date_from),
        date_to=_parse_optional_date(date_to, end_of_day=True),
        limit=2000,
    )

    if export_format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Occurred At (UTC)",
                "Computer Name",
                "Computer UUID",
                "Event Type",
                "Windows Username",
                "Software Name",
                "Software Version",
                "File Name",
                "File Extension",
                "File Size (Bytes)",
                "File Path",
                "Event UUID",
            ]
        )
        for ev in report["events"]:
            writer.writerow(
                [
                    ev["occurred_at"],
                    ev["computer_name"],
                    ev["computer_uuid"],
                    ev["event_type"],
                    ev["computer_username"] or "",
                    ev["software_name"] or "",
                    ev["software_version"] or "",
                    ev["file_name"] or "",
                    ev["file_extension"] or "",
                    ev["file_size"] if ev["file_size"] is not None else "",
                    ev["file_path"] or "",
                    ev["event_uuid"],
                ]
            )
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="monitorwatch-activity-report.csv"'
            },
        )

    return ActivityReportOut(**report)
