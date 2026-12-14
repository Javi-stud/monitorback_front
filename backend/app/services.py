"""Domain service layer for agent ingestion and event projection."""

from __future__ import annotations

from datetime import datetime

from .config import Settings
from .db import parse_utc_datetime, utc_now
from .repositories import MonitoringRepository
from .schemas import (
    AgentCommandOut,
    AgentConfigResponse,
    AgentEventIn,
    AgentEventsBatchRequest,
    AgentEventsBatchResponse,
    AgentHeartbeatRequest,
    AgentHeartbeatResponse,
    AgentRegisterRequest,
)


class AgentNotRegisteredError(Exception):
    """Raised when an unknown computer_uuid attempts heartbeat or event upload."""


class AgentService:
    """Coordinates agent registration, heartbeats, and event batch ingestion."""

    def __init__(self, repo: MonitoringRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    def register(self, payload: AgentRegisterRequest) -> AgentConfigResponse:
        now = utc_now()
        computer_id = self.repo.upsert_computer_registration(
            computer_uuid=str(payload.computer_uuid),
            computer_name=payload.computer_name.strip(),
            ip_address=payload.ip_address.strip(),
            mac_address=payload.mac_address.strip(),
            agent_version=payload.agent_version.strip(),
            now=now,
        )
        commands = [
            AgentCommandOut(id=cmd["id"], type=cmd["type"])
            for cmd in self.repo.get_pending_commands(computer_id)
        ]
        return AgentConfigResponse(
            heartbeat_interval_seconds=self.settings.heartbeat_interval_seconds,
            disconnection_timeout_seconds=self.settings.disconnection_timeout_seconds,
            latest_agent_version=self.settings.latest_agent_version,
            computer_id=computer_id,
            commands=commands,
        )

    def heartbeat(self, payload: AgentHeartbeatRequest) -> AgentHeartbeatResponse:
        computer = self.repo.get_computer_by_uuid(str(payload.computer_uuid))
        if not computer:
            raise AgentNotRegisteredError(f"Unknown computer_uuid: {payload.computer_uuid}")

        now = utc_now()
        computer_id = int(computer["id"])
        self.repo.record_heartbeat(
            computer_id=computer_id,
            agent_version=payload.agent_version.strip() or computer["agent_version"],
            now=now,
        )
        commands = [
            AgentCommandOut(id=cmd["id"], type=cmd["type"])
            for cmd in self.repo.get_pending_commands(computer_id)
        ]
        return AgentHeartbeatResponse(
            status="ok",
            server_time=now.isoformat() + "Z",
            commands=commands,
        )

    def ingest_events(self, payload: AgentEventsBatchRequest) -> AgentEventsBatchResponse:
        computer = self.repo.get_computer_by_uuid(str(payload.computer_uuid))
        if not computer:
            raise AgentNotRegisteredError(f"Unknown computer_uuid: {payload.computer_uuid}")

        computer_id = int(computer["id"])
        now = utc_now()
        accepted = 0
        duplicates = 0

        # Apply events chronologically so session/software projections reflect real order.
        ordered_events = sorted(
            payload.events,
            key=lambda ev: parse_utc_datetime(ev.occurred_at) or now,
        )

        for event in ordered_events:
            event_uuid = str(event.event_id)
            if self.repo.event_exists(event_uuid):
                duplicates += 1
                continue

            self._persist_and_project_event(computer_id=computer_id, event=event, now=now)
            accepted += 1

        self.repo.touch_computer_last_seen(computer_id=computer_id, now=now)

        return AgentEventsBatchResponse(
            status="ok",
            accepted=accepted,
            duplicates=duplicates,
            total_received=len(payload.events),
        )

    def _persist_and_project_event(
        self, *, computer_id: int, event: AgentEventIn, now: datetime
    ) -> None:
        event_uuid = str(event.event_id)
        event_type = event.type.strip().upper()
        occurred_at = parse_utc_datetime(event.occurred_at) or now
        install_dt = parse_utc_datetime(event.software_install_date)
        username = event.computer_username.strip() if event.computer_username else None

        file_ext = (event.file_extension or "").strip().lower() or None
        self.repo.insert_monitoring_event(
            event_uuid=event_uuid,
            computer_id=computer_id,
            event_type=event_type,
            occurred_at=occurred_at,
            received_at=now,
            computer_username=username,
            software_name=event.software_name.strip() if event.software_name else None,
            software_version=event.software_version.strip() if event.software_version else None,
            software_install_date=install_dt,
            file_name=event.file_name.strip() if event.file_name else None,
            file_extension=file_ext,
            file_size=event.file_size,
            file_path=event.file_path.strip() if event.file_path else None,
        )

        if event_type == "SOFTWARE_INSTALLED" and event.software_name:
            self.repo.upsert_software_installed(
                computer_id=computer_id,
                software_name=event.software_name.strip(),
                software_version=(event.software_version or "").strip(),
                installed_by_username=username,
                install_date=install_dt,
                occurred_at=occurred_at,
            )
        elif event_type == "SOFTWARE_UNINSTALLED" and event.software_name:
            self.repo.mark_software_uninstalled(
                computer_id=computer_id,
                software_name=event.software_name.strip(),
                software_version=(event.software_version or "").strip(),
                installed_by_username=username,
                occurred_at=occurred_at,
            )
        elif event_type == "FILE_DETECTED" and event.file_name:
            self.repo.insert_file_activity(
                event_uuid=event_uuid,
                computer_id=computer_id,
                computer_username=username,
                file_name=event.file_name.strip(),
                file_extension=file_ext or "",
                file_size=event.file_size or 0,
                file_path=(event.file_path or event.file_name).strip(),
                detected_at=occurred_at,
            )
        elif event_type == "STUDENT_LOGIN" and username:
            self.repo.open_user_session(
                computer_id=computer_id,
                username=username,
                login_event_uuid=event_uuid,
                logged_in_at=occurred_at,
                now=now,
            )
        elif event_type == "STUDENT_LOGOUT":
            self.repo.close_user_sessions(
                computer_id=computer_id,
                logout_event_uuid=event_uuid,
                logged_out_at=occurred_at,
                end_reason="LOGOUT",
                mark_computer_offline=False,
                now=now,
                username=username,
            )
        elif event_type in ("SYSTEM_SHUTDOWN", "SYSTEM_RESTART"):
            self.repo.close_user_sessions(
                computer_id=computer_id,
                logout_event_uuid=event_uuid,
                logged_out_at=occurred_at,
                end_reason=event_type,
                mark_computer_offline=True,
                now=now,
            )
