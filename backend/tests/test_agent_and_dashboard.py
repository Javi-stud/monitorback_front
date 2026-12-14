"""Unit and integration tests for MonitorWatch backend services, repository, auth, and routers."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException, Response

from app.auth import verify_admin_access, verify_agent_key
from app.config import Settings
from app.db import Database, parse_utc_datetime
from app.repositories import MonitoringRepository
from app.routers import dashboard, health
from app.schemas import (
    AgentEventsBatchRequest,
    AgentHeartbeatRequest,
    AgentRegisterRequest,
)
from app.services import AgentNotRegisteredError, AgentService


def test_auth_agent_and_admin_keys(test_settings: Settings) -> None:
    assert verify_agent_key(x_agent_key="test-agent-key", settings=test_settings) == "test-agent-key"

    with pytest.raises(HTTPException) as exc_missing:
        verify_agent_key(x_agent_key=None, settings=test_settings)
    assert exc_missing.value.status_code == 401

    with pytest.raises(HTTPException) as exc_bad:
        verify_agent_key(x_agent_key="wrong-key", settings=test_settings)
    assert exc_bad.value.status_code == 401

    # Open access when ADMIN_API_KEY is empty
    verify_admin_access(x_admin_key=None, settings=test_settings)

    protected = Settings(**{**test_settings.__dict__, "admin_api_key": "secret-admin"})
    with pytest.raises(HTTPException) as exc_admin:
        verify_admin_access(x_admin_key="nope", settings=protected)
    assert exc_admin.value.status_code == 401
    verify_admin_access(x_admin_key="secret-admin", settings=protected)


def test_agent_schema_accepts_dotnet_timestamps_and_truncates_oversized_fields() -> None:
    pc_uuid = str(uuid.uuid4())
    ev_uuid = str(uuid.uuid4())

    payload = AgentEventsBatchRequest.model_validate(
        {
            "computer_uuid": pc_uuid,
            "events": [
                {
                    "event_id": ev_uuid,
                    "type": "SOFTWARE_INSTALLED",
                    "occurred_at": "2026-12-09T02:50:12.1234567Z",
                    "computer_username": "LAB\\" + ("u" * 200),
                    "software_name": "App " + ("X" * 300),
                    "software_version": "1." + ("0" * 200),
                    "software_install_date": "2026-12-09T00:00:00Z",
                    "file_name": "f" * 300,
                    "file_extension": "." + ("ext" * 20),
                    "file_size": 123,
                    "file_path": "C:\\Users\\Student\\Downloads\\" + ("dir\\" * 300),
                }
            ],
        }
    )

    ev = payload.events[0]
    assert len(ev.computer_username or "") == 128
    assert len(ev.software_name or "") == 255
    assert len(ev.software_version or "") == 128
    assert len(ev.file_name or "") == 255
    assert len(ev.file_extension or "") == 32
    assert len(ev.file_path or "") == 1024
    parsed = parse_utc_datetime(ev.occurred_at)
    assert parsed is not None and parsed.tzinfo is None


def test_registration_heartbeat_and_pending_commands(
    repo_and_service: tuple[Database, MonitoringRepository, AgentService, Settings]
) -> None:
    db, repo, service, _ = repo_and_service
    pc_uuid = uuid.uuid4()

    with pytest.raises(AgentNotRegisteredError):
        service.heartbeat(AgentHeartbeatRequest(computer_uuid=pc_uuid, agent_version="1.0.0"))

    cfg = service.register(
        AgentRegisterRequest(
            computer_uuid=pc_uuid,
            computer_name="LAB-PC-01",
            ip_address="192.168.3.101",
            mac_address="AA-BB-CC-DD-EE-01",
            agent_version="1.0.0",
        )
    )
    assert cfg.computer_id >= 1
    assert cfg.heartbeat_interval_seconds == 30
    assert cfg.disconnection_timeout_seconds == 90
    assert cfg.commands == []

    # Queue a command directly and verify re-registration + heartbeat return it
    db_conn = repo.db
    db_conn.insert_and_get_id(
        "INSERT INTO agent_commands (computer_id, command_type, status, created_at) VALUES (?, ?, 'PENDING', ?)",
        (cfg.computer_id, "RESCAN_SOFTWARE", datetime.now(timezone.utc).replace(tzinfo=None)),
    )

    cfg2 = service.register(
        AgentRegisterRequest(
            computer_uuid=pc_uuid,
            computer_name="LAB-PC-01-RENAMED",
            ip_address="192.168.3.102",
            mac_address="AA-BB-CC-DD-EE-01",
            agent_version="1.0.1",
        )
    )
    assert cfg2.computer_id == cfg.computer_id
    assert len(cfg2.commands) == 1
    assert cfg2.commands[0].type == "RESCAN_SOFTWARE"

    hb = service.heartbeat(AgentHeartbeatRequest(computer_uuid=pc_uuid, agent_version="1.0.1"))
    assert hb.status == "ok"
    assert hb.server_time.endswith("Z")
    assert len(hb.commands) == 1

    detail = repo.get_computer_detail(cfg.computer_id)
    assert detail is not None
    assert detail["computer"]["computer_name"] == "LAB-PC-01-RENAMED"
    assert detail["computer"]["ip_address"] == "192.168.3.102"
    assert detail["computer"]["status"] == "ONLINE"


def test_event_batch_projections_dedup_and_chronological_order(
    repo_and_service: tuple[Database, MonitoringRepository, AgentService, Settings]
) -> None:
    _, repo, service, _ = repo_and_service
    pc_uuid = uuid.uuid4()
    cfg = service.register(
        AgentRegisterRequest(
            computer_uuid=pc_uuid,
            computer_name="LAB-PC-02",
            ip_address="192.168.3.105",
            mac_address="AA-BB-CC-DD-EE-02",
            agent_version="1.0.0",
        )
    )

    base = datetime(2026, 12, 9, 8, 0, 0, tzinfo=timezone.utc)
    login_id = uuid.uuid4()
    sw_install_id = uuid.uuid4()
    file_id = uuid.uuid4()
    sw_uninstall_id = uuid.uuid4()
    logout_id = uuid.uuid4()

    # Deliberately send events out of chronological order to test server sorting
    batch = AgentEventsBatchRequest.model_validate(
        {
            "computer_uuid": str(pc_uuid),
            "events": [
                {
                    "event_id": str(logout_id),
                    "type": "STUDENT_LOGOUT",
                    "occurred_at": (base + timedelta(minutes=30)).isoformat(),
                    "computer_username": "LAB\\student01",
                },
                {
                    "event_id": str(sw_uninstall_id),
                    "type": "SOFTWARE_UNINSTALLED",
                    "occurred_at": (base + timedelta(minutes=20)).isoformat(),
                    "computer_username": "LAB\\student01",
                    "software_name": "7-Zip 24.08",
                    "software_version": "24.08",
                },
                {
                    "event_id": str(file_id),
                    "type": "FILE_DETECTED",
                    "occurred_at": (base + timedelta(minutes=10)).isoformat(),
                    "computer_username": "LAB\\student01",
                    "file_name": "installer.exe",
                    "file_extension": ".EXE",
                    "file_size": 4096,
                    "file_path": "C:\\Users\\student01\\Downloads\\installer.exe",
                },
                {
                    "event_id": str(sw_install_id),
                    "type": "SOFTWARE_INSTALLED",
                    "occurred_at": (base + timedelta(minutes=5)).isoformat(),
                    "computer_username": "LAB\\student01",
                    "software_name": "7-Zip 24.08",
                    "software_version": "24.08",
                    "software_install_date": base.isoformat(),
                },
                {
                    "event_id": str(login_id),
                    "type": "STUDENT_LOGIN",
                    "occurred_at": base.isoformat(),
                    "computer_username": "LAB\\student01",
                },
            ],
        }
    )

    res1 = service.ingest_events(batch)
    assert res1.accepted == 5
    assert res1.duplicates == 0
    assert res1.total_received == 5

    # Resending same batch should deduplicate all 5
    res2 = service.ingest_events(batch)
    assert res2.accepted == 0
    assert res2.duplicates == 5
    assert res2.total_received == 5

    # Verify projections: install and uninstall produce separate reports
    sw_all, sw_total = repo.list_software(computer_id=cfg.computer_id, status="all")
    assert sw_total == 2
    assert sw_all[0]["is_installed"] is False
    assert sw_all[0]["event_type"] == "SOFTWARE_UNINSTALLED"
    assert sw_all[0]["uninstalled_at"] is not None
    assert sw_all[1]["is_installed"] is True
    assert sw_all[1]["event_type"] == "SOFTWARE_INSTALLED"
    assert sw_all[1]["uninstalled_at"] is None

    sw_installed, sw_installed_total = repo.list_software(
        computer_id=cfg.computer_id, status="installed"
    )
    assert sw_installed_total == 1
    assert sw_installed[0]["is_installed"] is True

    sw_uninstalled, sw_uninstalled_total = repo.list_software(
        computer_id=cfg.computer_id, status="uninstalled"
    )
    assert sw_uninstalled_total == 1
    assert sw_uninstalled[0]["is_installed"] is False

    # Currently installed count in computer summary reflects net state (0 after uninstall)
    detail_before_restart = repo.get_computer_detail(cfg.computer_id)
    assert detail_before_restart is not None
    assert detail_before_restart["computer"]["installed_software_count"] == 0

    files, file_total = repo.list_files(computer_id=cfg.computer_id, extension="exe")
    assert file_total == 1
    assert files[0]["file_extension"] == ".exe"
    assert files[0]["file_size"] == 4096

    sessions, sess_total = repo.list_sessions(computer_id=cfg.computer_id)
    assert sess_total == 1
    assert sessions[0]["is_active"] is False
    assert sessions[0]["end_reason"] == "LOGOUT"
    assert sessions[0]["duration_seconds"] == 1800

    # New login + SYSTEM_RESTART should mark computer OFFLINE and close session
    restart_batch = AgentEventsBatchRequest.model_validate(
        {
            "computer_uuid": str(pc_uuid),
            "events": [
                {
                    "event_id": str(uuid.uuid4()),
                    "type": "STUDENT_LOGIN",
                    "occurred_at": (base + timedelta(minutes=40)).isoformat(),
                    "computer_username": "LAB\\student02",
                },
                {
                    "event_id": str(uuid.uuid4()),
                    "type": "SYSTEM_RESTART",
                    "occurred_at": (base + timedelta(minutes=45)).isoformat(),
                },
            ],
        }
    )
    service.ingest_events(restart_batch)
    detail = repo.get_computer_detail(cfg.computer_id)
    assert detail is not None
    assert detail["computer"]["status"] == "OFFLINE"
    assert detail["computer"]["active_username"] is None
    assert detail["recent_sessions"][0]["end_reason"] == "SYSTEM_RESTART"


def test_dashboard_routers_and_csv_report(
    repo_and_service: tuple[Database, MonitoringRepository, AgentService, Settings]
) -> None:
    db, repo, service, _ = repo_and_service
    pc_uuid = uuid.uuid4()
    cfg = service.register(
        AgentRegisterRequest(
            computer_uuid=pc_uuid,
            computer_name="LAB-PC-03",
            ip_address="192.168.3.110",
            mac_address="AA-BB-CC-DD-EE-03",
            agent_version="1.0.0",
        )
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    service.ingest_events(
        AgentEventsBatchRequest.model_validate(
            {
                "computer_uuid": str(pc_uuid),
                "events": [
                    {
                        "event_id": str(uuid.uuid4()),
                        "type": "STUDENT_LOGIN",
                        "occurred_at": now_iso,
                        "computer_username": "student03",
                    },
                    {
                        "event_id": str(uuid.uuid4()),
                        "type": "FILE_DETECTED",
                        "occurred_at": now_iso,
                        "computer_username": "student03",
                        "file_name": "notes.pdf",
                        "file_extension": ".pdf",
                        "file_size": 2048,
                        "file_path": "C:\\Users\\student03\\Downloads\\notes.pdf",
                    },
                ],
            }
        )
    )

    health_resp = health.health_check(response=Response(), database=db)
    assert health_resp.status == "ok"
    assert health_resp.database == "ok"

    summary = dashboard.get_dashboard_summary(repo=repo)
    assert summary.total_computers == 1
    assert summary.online_computers == 1
    assert summary.active_sessions == 1
    assert summary.file_events_24h == 1
    assert summary.top_file_extensions[0]["extension"] == ".pdf"
    assert summary.top_file_names[0]["file_name"] == "notes.pdf"
    assert summary.top_file_names[0]["count"] == 1

    detail = dashboard.get_computer_detail(computer_id=cfg.computer_id, repo=repo)
    assert detail.computer.computer_name == "LAB-PC-03"

    with pytest.raises(HTTPException) as exc_404:
        dashboard.get_computer_detail(computer_id=99999, repo=repo)
    assert exc_404.value.status_code == 404

    csv_resp = dashboard.get_activity_report(
        computer_id=cfg.computer_id,
        event_type=None,
        username=None,
        date_from="2020-01-01",
        date_to="2030-12-31",
        export_format="csv",
        repo=repo,
    )
    assert isinstance(csv_resp, Response)
    assert "text/csv" in csv_resp.media_type
    rows = list(csv.reader(io.StringIO(csv_resp.body.decode("utf-8"))))
    assert rows[0][0] == "Occurred At (UTC)"
    assert len(rows) == 3  # header + 2 events

    with pytest.raises(HTTPException) as exc_bad_date:
        dashboard.list_events(
            date_from="not-a-date",
            repo=repo,
        )
    assert exc_bad_date.value.status_code == 422


def test_stale_heartbeat_marks_computer_offline(
    repo_and_service: tuple[Database, MonitoringRepository, AgentService, Settings]
) -> None:
    _, repo, service, _ = repo_and_service
    pc_uuid = uuid.uuid4()
    cfg = service.register(
        AgentRegisterRequest(
            computer_uuid=pc_uuid,
            computer_name="LAB-PC-04",
            ip_address="192.168.3.120",
            mac_address="AA-BB-CC-DD-EE-04",
            agent_version="1.0.0",
        )
    )
    stale_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=300)
    repo.db.execute(
        "UPDATE computers SET last_heartbeat_at = ? WHERE id = ?",
        (stale_time, cfg.computer_id),
    ).close()

    detail = repo.get_computer_detail(cfg.computer_id)
    assert detail is not None
    assert detail["computer"]["raw_status"] == "ONLINE"
    assert detail["computer"]["status"] == "OFFLINE"
    assert detail["computer"]["active_username"] is None


def test_frontend_files_present_and_aligned(test_settings: Settings) -> None:
    frontend = test_settings.frontend_dir
    for rel in ("index.html", "css/styles.css", "js/api.js", "js/components.js", "js/app.js", "assets/logo.svg"):
        assert (frontend / rel).is_file(), f"Missing frontend file: {rel}"

    api_js = (frontend / "js/api.js").read_text(encoding="utf-8")
    for endpoint in (
        "/api/health",
        "/api/dashboard/summary",
        "/api/computers",
        "/api/software",
        "/api/files",
        "/api/events",
        "/api/sessions",
        "/api/reports/activity",
    ):
        assert endpoint in api_js
