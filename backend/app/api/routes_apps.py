from __future__ import annotations
import uuid
import logging
from typing import List, Any, Dict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks

from app.domain.observability_models import App, AppCreate, AppUpdate
from app.core.container import get_app_repository, get_user_repository
from app.services.platform.application_member_sync import sync_assigned_applications_for_app
from app.services.platform.application_service import application_service
from app.core.dependencies import get_current_user, require_super_admin
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.services.audit_service import audit_service
from app.services.platform.store_factory import get_connections_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/applications", tags=["applications"])

@router.post("", response_model=App)
async def create_application(
    body: AppCreate, 
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_super_admin)
):
    conn = None
    conn_ds = None
    conn_store = get_connections_store()
    for ds in ("databricks", "snowflake", "bigquery"):
        candidate = conn_store.get_connection(ds, body.connection_id)
        if candidate:
            conn = candidate
            conn_ds = ds
            break
    if not conn:
        raise HTTPException(status_code=400, detail="Selected connection does not exist.")
    if not RbacScopeService.is_super_admin(current_user):
        conn_name = (conn.get("connection_name") or "").strip() or None
        if not RbacScopeService.connection_allowed(current_user, conn_ds or "", body.connection_id, conn_name):
            raise HTTPException(status_code=403, detail="Access denied for this connection.")
    mismatched_ds = [r for r in body.table_refs if r.datasource.lower() != (conn_ds or "").lower()]
    if mismatched_ds:
        raise HTTPException(
            status_code=400,
            detail="All application table_refs must use the datasource for the selected connection.",
        )

    app_id = f"app_{uuid.uuid4().hex[:8]}"
    owner_ids = list(dict.fromkeys([current_user.user_id, *(body.application_owner_ids or [])]))
    raw_members = body.application_member_ids or []
    member_ids = [m for m in raw_members if m and str(m).strip() and str(m).strip() not in {str(o).strip() for o in owner_ids}]

    new_app = App(
        app_id=app_id,
        name=body.name,
        description=body.description,
        connection_id=body.connection_id,
        team_owner_id=body.team_owner_id,
        application_member_ids=member_ids,
        application_owner_ids=owner_ids,
        tags=body.tags,
        table_refs=body.table_refs,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    created = get_app_repository().create_app(new_app)
    sync_assigned_applications_for_app(app_id, [], [], owner_ids, member_ids)
    
    # Audit log
    audit_service.log_action(
        user=current_user,
        action="CREATED",
        object_type="APPLICATION",
        object_id=app_id,
        details={
            "name": body.name,
            "connection_id": body.connection_id,
            "tables": [ref.model_dump() for ref in body.table_refs],
        }
    )
    
    # Trigger initial health computation
    background_tasks.add_task(application_service.compute_application_health, app_id)
    
    return created


@router.patch("/{app_id}", response_model=App)
async def update_application(
    app_id: str,
    body: AppUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_super_admin),
):
    app_raw = get_app_repository().get_app(app_id)
    if not app_raw:
        raise HTTPException(status_code=404, detail="Application not found")

    old_o = list(app_raw.application_owner_ids or [])
    old_m = list(app_raw.application_member_ids or [])

    # Security: require connection access for non-super admins
    if not RbacScopeService.is_super_admin(current_user):
        conn = None
        conn_ds = None
        conn_store = get_connections_store()
        for ds in ("databricks", "snowflake", "bigquery"):
            candidate = conn_store.get_connection(ds, app_raw.connection_id)
            if candidate:
                conn = candidate
                conn_ds = ds
                break
        conn_name = (conn.get("connection_name") or "").strip() if conn else None
        if not RbacScopeService.connection_allowed(current_user, conn_ds or "", app_raw.connection_id, conn_name):
            raise HTTPException(status_code=403, detail="Access denied for this application.")

    updates = body.model_dump(exclude_unset=True)
    if updates:
        if "application_owner_ids" in updates or "application_member_ids" in updates:
            new_o = list(updates["application_owner_ids"]) if "application_owner_ids" in updates else old_o
            new_m = list(updates["application_member_ids"]) if "application_member_ids" in updates else old_m
            owner_set = {str(x).strip() for x in new_o if x and str(x).strip()}
            new_m = [x for x in new_m if x and str(x).strip() and str(x).strip() not in owner_set]
            updates["application_owner_ids"] = new_o
            updates["application_member_ids"] = new_m
        updated = get_app_repository().update_app(app_id, updates)
    else:
        updated = app_raw
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update application")

    final = get_app_repository().get_app(app_id) or updated
    sync_assigned_applications_for_app(
        app_id,
        old_o,
        old_m,
        final.application_owner_ids or [],
        final.application_member_ids or [],
    )

    background_tasks.add_task(application_service.compute_application_health, app_id)
    return updated


@router.get("/{app_id}/members", response_model=Dict[str, Any])
async def get_application_members(app_id: str, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    app_raw = get_app_repository().get_app(app_id)
    if not app_raw:
        raise HTTPException(status_code=404, detail="Application not found")

    if not RbacScopeService.application_visible_to_user(current_user, app_raw):
        audit_service.log_access_denied(current_user, "APPLICATION", app_id)
        raise HTTPException(status_code=403, detail="Access denied for this application.")

    # Resolve user objects for UI suggestion lists.
    store = get_user_repository()
    all_users = store.list_users(caller_role="SUPER_ADMIN")
    members_set = set(app_raw.application_member_ids or [])
    owners_set = set(app_raw.application_owner_ids or [])
    # Owners are implicitly members
    members_set |= owners_set
    # Users granted access via User Management (assigned_application_ids) must appear here too
    for u in all_users:
        aids = getattr(u, "assigned_application_ids", None) or []
        if app_id in aids:
            members_set.add(u.user_id)
    members = []
    for u in all_users:
        if u.user_id in members_set:
            members.append({
                "user_id": u.user_id,
                "username": u.username,
                "name": u.name,
                "email": u.email,
                "role": ("OWNER" if u.user_id in owners_set else "ENGINEER"),
            })
    owners = [m for m in members if m["role"] == "OWNER"]
    others = [m for m in members if m["role"] != "OWNER"]
    return {"app_id": app_id, "owners": owners, "members": owners + others}

@router.get("", response_model=List[App])
async def list_applications(current_user: User = Depends(get_current_user)):
    apps = get_app_repository().list_apps()
    if RbacScopeService.is_super_admin(current_user):
        return apps
    return [a for a in apps if RbacScopeService.application_visible_to_user(current_user, a)]

@router.get("/{app_id}")
async def get_application(app_id: str, current_user: User = Depends(get_current_user)):
    # 1. Fetch raw app for security check
    app_raw = get_app_repository().get_app(app_id)
    if not app_raw:
        raise HTTPException(status_code=404, detail="Application not found")
        
    if not RbacScopeService.application_visible_to_user(current_user, app_raw):
        audit_service.log_access_denied(current_user, "APPLICATION", app_id)
        raise HTTPException(status_code=403, detail="Access denied for this application.")
            
    # 2. Return enriched details for UI drilldown
    details = await application_service.get_application_details(app_id)
    if not details:
        return app_raw # Fallback
        
    return details

@router.post("/{app_id}/recompute", response_model=Dict[str, Any])
async def recompute_app_health(app_id: str, current_user: User = Depends(get_current_user)):
    app_raw = get_app_repository().get_app(app_id)
    if not app_raw:
        raise HTTPException(status_code=404, detail="Application not found")
    if not RbacScopeService.application_visible_to_user(current_user, app_raw):
        raise HTTPException(status_code=403, detail="Access denied for this application.")
    result = await application_service.compute_application_health(app_id)
    if not result:
        raise HTTPException(status_code=404, detail="Application not found")
    return result

@router.get("/{app_id}/details", response_model=Dict[str, Any])
async def get_application_details(app_id: str, current_user: User = Depends(get_current_user)):
    app_raw = get_app_repository().get_app(app_id)
    if not app_raw:
        raise HTTPException(status_code=404, detail="Application not found")
    if not RbacScopeService.application_visible_to_user(current_user, app_raw):
        audit_service.log_access_denied(current_user, "APPLICATION", app_id)
        raise HTTPException(status_code=403, detail="Access denied for this application.")
    details = await application_service.get_application_details(app_id)
    if not details:
        raise HTTPException(status_code=404, detail="Application not found")
    return details
@router.delete("/{app_id}")
async def delete_application(app_id: str, current_user: User = Depends(require_super_admin)):
    app = get_app_repository().get_app(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")

    old_o = list(app.application_owner_ids or [])
    old_m = list(app.application_member_ids or [])
        
    # Security check: Admin can only delete if they have connection access or are super admin
    if not RbacScopeService.is_super_admin(current_user):
        allowed_ids = RbacScopeService.get_allowed_connections(current_user)
        if allowed_ids is not None and app.connection_id not in allowed_ids:
             raise HTTPException(status_code=403, detail="Not authorized to delete applications for this connection")

    success = get_app_repository().delete_app(app_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete application")

    sync_assigned_applications_for_app(app_id, old_o, old_m, [], [])

    # Audit log
    audit_service.log_action(
        user=current_user,
        action="DELETED",
        object_type="APPLICATION",
        object_id=app_id,
        details={"name": app.name}
    )
    
    return {"message": "Application deleted successfully"}
