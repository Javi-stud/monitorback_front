"""Pydantic v2 request and response schemas for Agent and Dashboard APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Agent <-> Server Schemas (snake_case matching LabMonitorAgent AgentJson)
# ---------------------------------------------------------------------------

def _truncate_str(value: Any, max_len: int) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped[:max_len] if len(stripped) > max_len else stripped
    return value


class AgentRegisterRequest(BaseModel):
    """Payload sent by LabMonitorAgent Worker.cs on POST /api/agent/register."""

    computer_uuid: UUID
    computer_name: str = Field(..., min_length=1, max_length=128)
    ip_address: str = Field(default="", max_length=64)
    mac_address: str = Field(default="", max_length=64)
    agent_version: str = Field(default="1.0.0", max_length=32)

    @field_validator("computer_name", mode="before")
    @classmethod
    def _cap_computer_name(cls, v: Any) -> Any:
        return _truncate_str(v, 128)

    @field_validator("ip_address", "mac_address", mode="before")
    @classmethod
    def _cap_network_fields(cls, v: Any) -> Any:
        return _truncate_str(v, 64)

    @field_validator("agent_version", mode="before")
    @classmethod
    def _cap_agent_version(cls, v: Any) -> Any:
        return _truncate_str(v, 32)


class AgentCommandOut(BaseModel):
    id: int
    type: str


class AgentConfigResponse(BaseModel):
    """Matches LabMonitorAgent.AgentConfig (snake_case)."""

    heartbeat_interval_seconds: int
    disconnection_timeout_seconds: int
    latest_agent_version: str
    computer_id: int
    commands: list[AgentCommandOut] = Field(default_factory=list)


class AgentHeartbeatRequest(BaseModel):
    """Payload sent by LabMonitorAgent Worker.cs on POST /api/agent/heartbeat."""

    computer_uuid: UUID
    agent_version: str = Field(default="1.0.0", max_length=32)

    @field_validator("agent_version", mode="before")
    @classmethod
    def _cap_agent_version(cls, v: Any) -> Any:
        return _truncate_str(v, 32)


class AgentHeartbeatResponse(BaseModel):
    status: str = "ok"
    server_time: str
    commands: list[AgentCommandOut] = Field(default_factory=list)


class AgentEventIn(BaseModel):
    """Matches LabMonitorAgent.AgentEvent serialized with SnakeCaseLower."""

    event_id: UUID
    type: str = Field(..., min_length=1, max_length=48)
    occurred_at: datetime
    computer_username: str | None = Field(default=None, max_length=128)

    # Software fields
    software_name: str | None = Field(default=None, max_length=255)
    software_version: str | None = Field(default=None, max_length=128)
    software_install_date: datetime | None = None

    # File fields
    file_name: str | None = Field(default=None, max_length=255)
    file_extension: str | None = Field(default=None, max_length=32)
    file_size: int | None = Field(default=None, ge=0)
    file_path: str | None = Field(default=None, max_length=1024)

    @field_validator("type", mode="before")
    @classmethod
    def _cap_type(cls, v: Any) -> Any:
        return _truncate_str(v, 48)

    @field_validator("computer_username", "software_version", mode="before")
    @classmethod
    def _cap_128(cls, v: Any) -> Any:
        return _truncate_str(v, 128)

    @field_validator("software_name", "file_name", mode="before")
    @classmethod
    def _cap_255(cls, v: Any) -> Any:
        return _truncate_str(v, 255)

    @field_validator("file_extension", mode="before")
    @classmethod
    def _cap_32(cls, v: Any) -> Any:
        return _truncate_str(v, 32)

    @field_validator("file_path", mode="before")
    @classmethod
    def _cap_1024(cls, v: Any) -> Any:
        return _truncate_str(v, 1024)


class AgentEventsBatchRequest(BaseModel):
    """Payload sent by AgentEventSender.cs on POST /api/agent/events."""

    computer_uuid: UUID
    events: list[AgentEventIn] = Field(default_factory=list)


class AgentEventsBatchResponse(BaseModel):
    status: str = "ok"
    accepted: int
    duplicates: int
    total_received: int


# ---------------------------------------------------------------------------
# Dashboard API Schemas
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    status: str
    database: str
    timestamp: str


class ComputerSummaryOut(BaseModel):
    id: int
    computer_uuid: str
    computer_name: str
    ip_address: str
    mac_address: str
    agent_version: str
    active_username: str | None
    status: str
    raw_status: str
    registered_at: str
    last_seen_at: str
    last_heartbeat_at: str | None
    installed_software_count: int = 0
    file_event_count: int = 0
    total_event_count: int = 0


class EventOut(BaseModel):
    id: int
    event_uuid: str
    computer_id: int
    computer_uuid: str
    computer_name: str
    event_type: str
    occurred_at: str
    received_at: str
    computer_username: str | None = None
    software_name: str | None = None
    software_version: str | None = None
    software_install_date: str | None = None
    file_name: str | None = None
    file_extension: str | None = None
    file_size: int | None = None
    file_path: str | None = None


class SoftwareRecordOut(BaseModel):
    id: int
    computer_id: int
    computer_uuid: str
    computer_name: str
    software_name: str
    software_version: str
    installed_by_username: str | None = None
    install_date: str | None = None
    first_detected_at: str
    last_detected_at: str
    is_installed: bool
    event_type: str | None = None
    uninstalled_at: str | None = None


class FileActivityOut(BaseModel):
    id: int
    event_uuid: str
    computer_id: int
    computer_uuid: str
    computer_name: str
    computer_username: str | None = None
    file_name: str
    file_extension: str
    file_size: int
    file_path: str
    detected_at: str


class UserSessionOut(BaseModel):
    id: int
    computer_id: int
    computer_uuid: str
    computer_name: str
    username: str
    logged_in_at: str
    logged_out_at: str | None = None
    end_reason: str | None = None
    is_active: bool
    duration_seconds: int | None = None


class ComputerDetailOut(BaseModel):
    computer: ComputerSummaryOut
    installed_software: list[SoftwareRecordOut]
    recent_files: list[FileActivityOut]
    recent_events: list[EventOut]
    recent_sessions: list[UserSessionOut]


class PaginatedResponse(BaseModel):
    items: list[Any]
    total: int
    limit: int
    offset: int


class DashboardSummaryOut(BaseModel):
    total_computers: int
    online_computers: int
    offline_computers: int
    active_sessions: int
    installed_software_total: int
    software_events_24h: int
    file_events_24h: int
    total_events: int
    disconnection_timeout_seconds: int
    event_breakdown: dict[str, int]
    top_file_extensions: list[dict[str, Any]]
    top_file_names: list[dict[str, Any]] = Field(default_factory=list)
    computers: list[ComputerSummaryOut]
    recent_events: list[EventOut]


class ActivityReportOut(BaseModel):
    generated_at: str
    filters: dict[str, Any]
    total_events: int
    by_event_type: dict[str, int]
    by_computer: list[dict[str, Any]]
    events: list[EventOut]
