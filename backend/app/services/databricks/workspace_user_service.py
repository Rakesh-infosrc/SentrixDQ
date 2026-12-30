"""JIT workspace user resolution for Databricks Apps (reuses existing RBAC stores)."""

from __future__ import annotations

import logging
import os
import threading
import time
from uuid import uuid4

import requests
from fastapi import BackgroundTasks, HTTPException, Request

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
_APP_ACL_CACHE: dict[str, tuple[float, list[dict]]] = {}
_APP_ACL_TTL_SEC = 15.0
_JIT_PROVISION_LOCK = threading.Lock()


def invalidate_app_acl_cache() -> None:
    _APP_ACL_CACHE.clear()


def sync_databricks_app_user_access(email: str, *, grant: bool) -> dict[str, Any]:
    """Sync a user's Databricks App `CAN_USE` permission with SentrixDQ Governance & RBAC."""
    clean_email = str(email or "").strip()
    if not clean_email or "@" not in clean_email or not is_workspace_identity_active():
        return {"synced": False, "reason": "skipped"}

    app_name = (os.getenv("DATABRICKS_APP_NAME") or "sentrixdq").strip()
    invalidate_app_acl_cache()
    try:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
        if grant:
            w.api_client.do(
                "PATCH",
                f"/api/2.0/permissions/apps/{app_name}",
                body={
                    "access_control_list": [
                        {"user_name": clean_email, "permission_level": "CAN_USE"}
                    ]
                },
            )
            return {"synced": True, "action": "granted", "email": clean_email}

        current = w.api_client.do("GET", f"/api/2.0/permissions/apps/{app_name}")
        acl = current.get("access_control_list") if isinstance(current, dict) else []
        kept_entries: list[dict[str, str]] = []
        removed = False
        for entry in acl or []:
            if not isinstance(entry, dict):
                continue
            user_name = str(entry.get("user_name") or "").strip()
            if user_name and user_name.lower() == clean_email.lower():
                removed = True
                continue
            perms = entry.get("all_permissions") or []
            direct_perm = next(
                (p for p in perms if isinstance(p, dict) and not p.get("inherited")),
                None,
            )
            if not direct_perm:
                continue
            level = str(direct_perm.get("permission_level") or "").strip()
            if not level:
                continue
            if user_name:
                kept_entries.append({"user_name": user_name, "permission_level": level})
            elif entry.get("service_principal_name"):
                kept_entries.append(
                    {
                        "service_principal_name": str(entry["service_principal_name"]).strip(),
                        "permission_level": level,
                    }
                )
            elif entry.get("group_name"):
                kept_entries.append(
                    {
                        "group_name": str(entry["group_name"]).strip(),
                        "permission_level": level,
                    }
                )
        if removed:
            w.api_client.do(
                "PUT",
                f"/api/2.0/permissions/apps/{app_name}",
                body={"access_control_list": kept_entries},
            )
        return {"synced": True, "action": "revoked" if removed else "not_present", "email": clean_email}
    except Exception as exc:
        logger.warning("[workspace-identity] App ACL sync (%s, grant=%s) failed: %s", clean_email, grant, exc)
        return {"synced": False, "warning": str(exc)}


def _get_databricks_app_acl() -> list[dict] | None:
    """Fetch Databricks App ACL via Service Principal (cached 15s for instant revocation)."""
    app_name = (os.getenv("DATABRICKS_APP_NAME") or "sentrixdq").strip()
    now = time.time()
    cached = _APP_ACL_CACHE.get(app_name)
    if cached and now - cached[0] < _APP_ACL_TTL_SEC:
        return cached[1]
    try:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
        resp = w.api_client.do("GET", f"/api/2.0/permissions/apps/{app_name}")
        acl = resp.get("access_control_list") if isinstance(resp, dict) else None
        if isinstance(acl, list):
            _APP_ACL_CACHE[app_name] = (now, acl)
            return acl
    except Exception as exc:
        logger.warning("[workspace-identity] App ACL check failed: %s", exc)
    return None


def _enforce_databricks_app_acl(request: Request, identity: dict[str, str]) -> None:
    """Deny access immediately if user was removed from Databricks App permissions."""
    acl = _get_databricks_app_acl()
    if acl is None:
        return
    email = str(identity.get("email") or "").strip().lower()
    username = str(identity.get("username") or "").strip().lower()
    for entry in acl:
        if not isinstance(entry, dict):
            continue
        user_name = str(entry.get("user_name") or "").strip().lower()
        group_name = str(entry.get("group_name") or "").strip().lower()
        if group_name == "users":
            return
        if user_name and user_name in {email, username}:
            return
        if group_name == "admins" and _is_databricks_workspace_admin(request, identity):
            return
    raise HTTPException(
        status_code=403,
        detail="Permission Required: your access to this Databricks App has been revoked.",
    )


def _has_app_can_manage(identity: dict[str, str]) -> bool:
    """Return True if the user has direct CAN_MANAGE permission on this Databricks App."""
    acl = _get_databricks_app_acl()
    if not acl:
        return False
    email = str(identity.get("email") or "").strip().lower()
    username = str(identity.get("username") or "").strip().lower()
    for entry in acl:
        if not isinstance(entry, dict):
            continue
        user_name = str(entry.get("user_name") or "").strip().lower()
        if user_name and user_name in {email, username}:
            perms = entry.get("all_permissions") or []
            if any(
                isinstance(p, dict) and str(p.get("permission_level") or "").upper() == "CAN_MANAGE"
                for p in perms
            ):
                return True
    return False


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
    if _has_app_can_manage(identity):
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
    email_lower = str(identity.get("email") or "").strip().lower()
    with _JIT_PROVISION_LOCK:
        user_repo = get_user_repository()
        if user_repo.get_user_by_username(username):
            return
        if email_lower:
            try:
                if any(str(u.email or "").strip().lower() == email_lower for u in user_repo.list_users()):
                    return
            except Exception:
                pass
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

    _enforce_databricks_app_acl(request, identity)

    user_repo = get_user_repository()
    try:
        existing = user_repo.get_user_by_username(identity["username"])
        if identity.get("email"):
            email_lower = str(identity["email"]).strip().lower()
            try:
                all_users = user_repo.list_users()
                named_match = next(
                    (
                        u
                        for u in all_users
                        if str(u.email or "").strip().lower() == email_lower
                        and (
                            (str(u.name or "").strip() and str(u.name or "").strip().lower() != email_lower)
                            or "@" not in str(u.username or "")
                        )
                    ),
                    None,
                )
                if named_match:
                    existing = named_match
                elif not existing:
                    existing = next(
                        (u for u in all_users if str(u.email or "").strip().lower() == email_lower),
                        None,
                    )
            except Exception:
                pass
        if existing:
            if not getattr(existing, "is_active", True):
                raise HTTPException(
                    status_code=403,
                    detail="Your account has been disabled by an administrator.",
                )
            # Ensure Databricks App managers / first workspace admin keep SUPER_ADMIN.
            if existing.role == UserRole.USER and _has_app_can_manage(identity):
                try:
                    user_repo.update_user(existing.user_id, {"role": UserRole.SUPER_ADMIN.value})
                    existing = user_repo.get_user_by_username(existing.username) or existing
                except Exception:
                    existing = existing.model_copy(update={"role": UserRole.SUPER_ADMIN})
            elif existing.role == UserRole.USER and existing.org_id == "workspace":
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
    except HTTPException:
        raise
    except Exception as exc:
        logger.debug("[workspace-identity] user lookup failed: %s", exc)
        return _session_user_from_identity(
            identity, is_admin=_is_databricks_workspace_admin(request, identity)
        )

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
