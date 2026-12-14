"""Authentication helpers for Agent API key and optional Admin API key."""

from __future__ import annotations

import hmac

from fastapi import Depends, Header, HTTPException, status

from .config import Settings, get_settings


def verify_agent_key(
    x_agent_key: str | None = Header(default=None, alias="X-Agent-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate the X-Agent-Key header sent by MonitorWatch Windows Agents."""
    if not x_agent_key or not hmac.compare_digest(x_agent_key, settings.agent_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Agent-Key header.",
        )
    return x_agent_key


def verify_admin_access(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce optional X-Admin-Key when ADMIN_API_KEY is configured."""
    if not settings.admin_api_key:
        return
    if not x_admin_key or not hmac.compare_digest(x_admin_key, settings.admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header.",
        )
