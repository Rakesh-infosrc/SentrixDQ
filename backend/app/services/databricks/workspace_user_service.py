"""JIT workspace user resolution for Databricks Apps (reuses existing RBAC stores)."""

from __future__ import annotations

import logging
from uuid import uuid4

from fastapi import BackgroundTasks, Request

from app.core.container import get_user_repository
from app.domain.auth_models import User, UserRole
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    is_workspace_identity_active,
    resolve_workspace_user_identity,
)

logger = logging.getLogger(__name__)


def _session_user_from_identity(identity: dict[str, str]) -> User:
    username = identity["username"]
    return User(
        user_id=f"ws-{username}",
        username=username,
        email=identity.get("email") or f"{username}@workspace.local",
        password_hash="",
        name=identity.get("name") or username,
        role=UserRole.USER,
        is_active=True,
        org_id="workspace",
        allowed_datasources=["databricks"],
        allowed_connections=[WORKSPACE_CONNECTION_ID, "*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


def _jit_provision_user(identity: dict[str, str]) -> None:
    username = identity["username"]
    user_repo = get_user_repository()
    if user_repo.get_user_by_username(username):
        return
    user = User(
        user_id=f"user_{uuid4().hex[:12]}",
        username=username,
        email=identity.get("email") or f"{username}@workspace.local",
        password_hash="",
        name=identity.get("name") or username,
        role=UserRole.USER,
        is_active=True,
        org_id="workspace",
        created_by="workspace-identity",
    )
    try:
        user_repo.create_user(
            user,
            allowed_datasources=["databricks"],
            allowed_connections=[WORKSPACE_CONNECTION_ID, "*"],
            allowed_tables=["*"],
            allowed_dashboards=["*"],
        )
        logger.info("[workspace-identity] provisioned user %s", username)
    except Exception as exc:
        logger.debug("[workspace-identity] JIT user provision skipped for %s: %s", username, exc)


def resolve_or_provision_workspace_user(
    request: Request,
    background_tasks: BackgroundTasks | None = None,
) -> User | None:
    if not is_workspace_identity_active():
        return None

    identity = resolve_workspace_user_identity(dict(request.headers))
    if not identity.get("username"):
        return None

    user_repo = get_user_repository()
    try:
        existing = user_repo.get_user_by_username(identity["username"])
        if existing:
            return existing
    except Exception as exc:
        logger.debug("[workspace-identity] user lookup failed: %s", exc)
        return _session_user_from_identity(identity)

    if background_tasks is not None:
        background_tasks.add_task(_jit_provision_user, identity)
    else:
        _jit_provision_user(identity)

    try:
        provisioned = user_repo.get_user_by_username(identity["username"])
        if provisioned:
            return provisioned
    except Exception:
        pass
    return _session_user_from_identity(identity)
