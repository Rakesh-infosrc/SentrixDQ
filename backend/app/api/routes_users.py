"""User, role, scope & audit administration endpoints (/api/admin/users, /api/admin/audit-logs)."""

from __future__ import annotations

import logging
from typing import Any, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.container import get_user_repository
from app.core.dependencies import USER_CACHE, require_admin, require_super_admin
from app.domain.auth_models import User, UserRole
from app.services.audit_service import audit_service
from app.services.auth_service import AuthService
from app.services.databricks.workspace_user_service import sync_databricks_app_user_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin-governance"])


class UserCreateBody(BaseModel):
    username: str = Field(..., min_length=2)
    email: str = Field(..., min_length=3)
    name: str = Field(..., min_length=1)
    password: str = Field(..., min_length=6)
    role: UserRole = UserRole.USER
    org_id: str = "root"
    allowed_datasources: List[str] = Field(default_factory=lambda: ["databricks"])
    allowed_connections: List[str] = Field(default_factory=list)
    allowed_tables: List[str] = Field(default_factory=list)
    allowed_dashboards: List[str] = Field(default_factory=list)


class UserUpdateBody(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=6)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    allowed_datasources: Optional[List[str]] = None
    allowed_connections: Optional[List[str]] = None
    allowed_tables: Optional[List[str]] = None
    allowed_dashboards: Optional[List[str]] = None


def _sanitize_user(user: User) -> dict[str, Any]:
    return {
        "user_id": user.user_id,
        "username": user.username,
        "email": user.email,
        "name": user.name,
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "is_active": bool(user.is_active),
        "org_id": user.org_id,
        "team_ids": list(user.team_ids or []),
        "assigned_application_ids": list(user.assigned_application_ids or []),
        "managed_by": user.managed_by,
        "created_by": user.created_by,
        "allowed_datasources": list(user.allowed_datasources or []),
        "allowed_connections": list(user.allowed_connections or []),
        "allowed_tables": list(user.allowed_tables or []),
        "allowed_dashboards": list(user.allowed_dashboards or []),
        "created_at": user.created_at.isoformat() if hasattr(user.created_at, "isoformat") else user.created_at,
        "last_login": user.last_login.isoformat() if hasattr(user.last_login, "isoformat") else user.last_login,
    }


def _invalidate_user_caches(username: str | None) -> None:
    if username and username in USER_CACHE:
        USER_CACHE.pop(username, None)
    try:
        from app.services.rbac_scope_service import _EFFECTIVE_SCOPE_CACHE

        _EFFECTIVE_SCOPE_CACHE.clear()
    except Exception:
        pass


@router.get("/users")
def list_users(
    current_user: User = Depends(require_admin),
) -> list[dict[str, Any]]:
    repo = get_user_repository()
    is_super = current_user.role == UserRole.SUPER_ADMIN
    if is_super:
        users = repo.list_users(caller_role="SUPER_ADMIN")
    else:
        users = repo.list_users(
            org_id=current_user.org_id,
            managed_by=current_user.username,
            caller_role="ADMIN",
        )
    return [_sanitize_user(u) for u in users]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreateBody,
    current_user: User = Depends(require_admin),
) -> dict[str, Any]:
    if current_user.role != UserRole.SUPER_ADMIN and body.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        audit_service.log_access_denied(current_user, "USER_CREATE", f"role={body.role}")
        raise HTTPException(
            status_code=403,
            detail="Only Super Admins can create Admin or Super Admin accounts.",
        )

    repo = get_user_repository()
    if repo.get_user_by_username(body.username.strip()):
        raise HTTPException(status_code=409, detail=f"Username '{body.username}' already exists.")

    uid = f"user_{uuid4().hex[:10]}"
    user = User(
        user_id=uid,
        username=body.username.strip(),
        email=body.email.strip(),
        password_hash=AuthService.hash_password(body.password),
        name=body.name.strip(),
        role=body.role,
        is_active=True,
        org_id=current_user.org_id if current_user.role != UserRole.SUPER_ADMIN else body.org_id,
        managed_by=current_user.username,
        created_by=current_user.username,
        allowed_datasources=body.allowed_datasources,
        allowed_connections=body.allowed_connections,
        allowed_tables=body.allowed_tables,
        allowed_dashboards=body.allowed_dashboards,
    )
    repo.create_user(
        user,
        body.allowed_datasources,
        allowed_connections=body.allowed_connections,
        allowed_tables=body.allowed_tables,
        allowed_dashboards=body.allowed_dashboards,
    )
    _invalidate_user_caches(user.username)
    app_sync = sync_databricks_app_user_access(user.email, grant=True)
    audit_service.log_activity(
        user=current_user,
        action="CREATE_USER",
        resource_type="USER",
        resource_id=uid,
        details={"username": user.username, "role": str(user.role), "databricks_app_sync": app_sync},
    )
    res = _sanitize_user(user)
    res["databricks_app_sync"] = app_sync
    return res


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdateBody,
    current_user: User = Depends(require_admin),
) -> dict[str, Any]:
    repo = get_user_repository()
    found, raw_doc = repo.get_user_raw_by_id(user_id)
    if not found or not raw_doc:
        raise HTTPException(status_code=404, detail="User not found.")

    target_role = str(raw_doc.get("role") or "").upper()
    if current_user.role != UserRole.SUPER_ADMIN:
        if target_role in {"SUPER_ADMIN", "ADMIN"}:
            audit_service.log_access_denied(current_user, "USER_UPDATE", user_id)
            raise HTTPException(status_code=403, detail="Only Super Admins can modify Admin accounts.")
        if body.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
            audit_service.log_access_denied(current_user, "USER_PROMOTE", user_id)
            raise HTTPException(status_code=403, detail="Only Super Admins can assign Admin roles.")
        owner = str(raw_doc.get("managed_by") or raw_doc.get("created_by") or "")
        if owner and owner.casefold() != current_user.username.casefold():
            audit_service.log_access_denied(current_user, "USER_UPDATE", user_id)
            raise HTTPException(status_code=403, detail="You can only manage users you created.")

    if user_id == current_user.user_id and body.is_active is False:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")

    updates = body.model_dump(exclude_unset=True)
    if updates:
        repo.update_user(user_id, updates)

    if "is_active" in updates and raw_doc.get("email"):
        sync_databricks_app_user_access(str(raw_doc["email"]), grant=bool(updates["is_active"]))

    _invalidate_user_caches(raw_doc.get("username"))
    updated = repo.get_user_by_username(str(raw_doc.get("username")))
    audit_service.log_activity(
        user=current_user,
        action="UPDATE_USER",
        resource_type="USER",
        resource_id=user_id,
        details={k: v for k, v in updates.items() if k != "password"},
    )
    if updated:
        return _sanitize_user(updated)
    return {"status": "updated", "user_id": user_id}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    current_user: User = Depends(require_super_admin),
) -> dict[str, Any]:
    if user_id == current_user.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account.")
    repo = get_user_repository()
    found, raw_doc = repo.get_user_raw_by_id(user_id)
    if not found or not raw_doc:
        raise HTTPException(status_code=404, detail="User not found.")
    repo.delete_user(user_id)
    if raw_doc.get("email"):
        sync_databricks_app_user_access(str(raw_doc["email"]), grant=False)
    _invalidate_user_caches(raw_doc.get("username"))
    audit_service.log_activity(
        user=current_user,
        action="DELETE_USER",
        resource_type="USER",
        resource_id=user_id,
        details={"username": raw_doc.get("username")},
    )
    return {"status": "deleted", "user_id": user_id}


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    username: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    object_type: Optional[str] = Query(None),
    current_user: User = Depends(require_admin),
) -> dict[str, Any]:
    repo = get_user_repository()
    list_fn = getattr(repo, "list_audit_logs", None)
    if callable(list_fn):
        items = list_fn(limit=limit, username=username, action=action, object_type=object_type)
    else:
        items = []
    return {"items": items, "count": len(items)}
