"""JIT workspace user resolution for Databricks Apps (reuses existing RBAC stores)."""

from __future__ import annotations

import logging
import os
import time
from uuid import uuid4

import requests
from fastapi import BackgroundTasks, Request

from app.core.container import get_user_repository
from app.domain.auth_models import User, UserRole
from app.services.databricks.workspace_identity import (
    WORKSPACE_CONNECTION_ID,
    extract_user_access_token,
    is_workspace_identity_active,
    resolve_workspace_user_identity,
    workspace_host,
)

logger = logging.getLogger(__name__)

_WS_ADMIN_CACHE: dict[str, tuple[float, bool]] = {}
_WS_ADMIN_TTL_SEC = 300.0


def _is_databricks_workspace_admin(request: Request, identity: dict[str, str]) -> bool:
    username = str(identity.get("username") or "").strip().lower()
    email = str(identity.get("email") or "").strip().lower()
    allowlist = {
        x.strip().lower()
        for x in (os.getenv("WORKSPACE_ADMIN_EMAILS") or "").split(",")
        if x.strip()
    }
    if (username and username in allowlist) or (email and email in allowlist):
        return True

    cache_key = email or username
    if not cache_key:
        return False
    now = time.time()
    cached = _WS_ADMIN_CACHE.get(cache_key)
    if cached and now - cached[0] < _WS_ADMIN_TTL_SEC:
        return cached[1]

    token = extract_user_access_token(dict(request.headers))
    host = (workspace_host() or "").strip().removeprefix("https://").removeprefix("http://").strip("/")
    is_admin = False
    if token and host:
        try:
            resp = requests.get(
                f"https://{host}/api/2.0/preview/scim/v2/Me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=4,
            )
            if resp.status_code == 200:
                groups = resp.json().get("groups") or []
                is_admin = any(
                    str(g.get("display") or "").strip().lower() == "admins"
                    for g in groups
                    if isinstance(g, dict)
                )
        except Exception as exc:
            logger.debug("[workspace-identity] SCIM /Me admin check failed: %s", exc)
    _WS_ADMIN_CACHE[cache_key] = (now, is_admin)
    return is_admin


def _session_user_from_identity(identity: dict[str, str], *, is_admin: bool = False) -> User:
    username = identity["username"]
    return User(
        user_id=f"ws-{username}",
        username=username,
        email=identity.get("email") or f"{username}@workspace.local",
        password_hash="",
        name=identity.get("name") or username,
        role=UserRole.SUPER_ADMIN if is_admin else UserRole.USER,
        is_active=True,
        org_id="workspace",
        allowed_datasources=["databricks"],
        allowed_connections=[WORKSPACE_CONNECTION_ID, "*"],
        allowed_tables=["*"],
        allowed_dashboards=["*"],
    )


def _jit_provision_user(identity: dict[str, str], *, is_admin: bool = False) -> None:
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
        role=UserRole.SUPER_ADMIN if is_admin else UserRole.USER,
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
        logger.info("[workspace-identity] provisioned user %s (role=%s)", username, user.role.value)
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
        if not existing and identity.get("email"):
            email_lower = str(identity["email"]).strip().lower()
            try:
                existing = next(
                    (
                        u
                        for u in user_repo.list_users()
                        if str(u.email or "").strip().lower() == email_lower
                    ),
                    None,
                )
            except Exception:
                existing = None
        if existing:
            # Bootstrap first Databricks workspace admin into SUPER_ADMIN if none exists yet.
            if existing.role == UserRole.USER and existing.org_id == "workspace":
                try:
                    ws_admins = [
                        u
                        for u in user_repo.list_users(org_id="workspace")
                        if u.role == UserRole.SUPER_ADMIN
                    ]
                    if not ws_admins and _is_databricks_workspace_admin(request, identity):
                        user_repo.update_user(existing.user_id, {"role": UserRole.SUPER_ADMIN.value})
                        existing = user_repo.get_user_by_username(identity["username"]) or existing
                except Exception as exc:
                    logger.debug("[workspace-identity] workspace admin bootstrap check skipped: %s", exc)
            return existing
    except Exception as exc:
        logger.debug("[workspace-identity] user lookup failed: %s", exc)
        return _session_user_from_identity(identity)

    is_admin = _is_databricks_workspace_admin(request, identity)
    if background_tasks is not None:
        background_tasks.add_task(_jit_provision_user, identity, is_admin=is_admin)
    else:
        _jit_provision_user(identity, is_admin=is_admin)

    try:
        provisioned = user_repo.get_user_by_username(identity["username"])
        if provisioned:
            return provisioned
    except Exception:
        pass
    return _session_user_from_identity(identity, is_admin=is_admin)
