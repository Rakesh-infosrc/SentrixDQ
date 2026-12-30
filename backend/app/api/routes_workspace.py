"""Workspace identity configuration and context for Databricks Apps."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.databricks.workspace_connection_service import (
    ensure_workspace_connection,
    workspace_context_payload,
)
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    is_workspace_identity_active,
    resolve_workspace_user_identity,
    workspace_host,
)
from app.core.request_context import get_request_headers

router = APIRouter(prefix="/workspace", tags=["workspace"])


@router.get("/config")
def get_workspace_config() -> dict[str, Any]:
    """Fast public feature flags for the SPA (no warehouse/catalog queries on startup)."""
    identity = resolve_workspace_user_identity(get_request_headers())
    return {
        "native": is_workspace_identity_active(),
        "connection_id": WORKSPACE_CONNECTION_ID,
        "workspace_host": workspace_host(),
        "authenticated": bool(identity.get("username")),
        "user_hint": {
            "username": identity.get("username"),
            "email": identity.get("email"),
            "name": identity.get("name"),
        },
    }


@router.get("/context")
def get_workspace_context(current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    if not is_workspace_identity_active():
        return {"native": False}
    ensure_workspace_connection()
    payload = workspace_context_payload()
    payload["user"] = {
        "user_id": current_user.user_id,
        "username": current_user.username,
        "role": current_user.role,
    }
    return payload
