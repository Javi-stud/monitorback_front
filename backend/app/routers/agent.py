"""Agent ingestion endpoints matching LabMonitorAgent HTTP client contracts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from ..auth import verify_agent_key
from ..deps import get_agent_service
from ..schemas import (
    AgentConfigResponse,
    AgentEventsBatchRequest,
    AgentEventsBatchResponse,
    AgentHeartbeatRequest,
    AgentHeartbeatResponse,
    AgentRegisterRequest,
)
from ..services import AgentNotRegisteredError, AgentService

router = APIRouter(
    prefix="/api/agent",
    tags=["agent"],
    dependencies=[Depends(verify_agent_key)],
)


@router.post("/register", response_model=AgentConfigResponse)
def register_agent(
    payload: AgentRegisterRequest,
    service: AgentService = Depends(get_agent_service),
) -> AgentConfigResponse:
    """Register or refresh a laboratory computer and return agent configuration."""
    return service.register(payload)


@router.post("/heartbeat", response_model=AgentHeartbeatResponse)
def agent_heartbeat(
    payload: AgentHeartbeatRequest,
    service: AgentService = Depends(get_agent_service),
) -> AgentHeartbeatResponse:
    """Record a heartbeat for an active laboratory computer."""
    try:
        return service.heartbeat(payload)
    except AgentNotRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post("/events", response_model=AgentEventsBatchResponse)
def ingest_agent_events(
    payload: AgentEventsBatchRequest,
    service: AgentService = Depends(get_agent_service),
) -> AgentEventsBatchResponse:
    """Ingest a batch of monitoring events with EventId idempotency."""
    try:
        return service.ingest_events(payload)
    except AgentNotRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
