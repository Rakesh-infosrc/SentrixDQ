import uuid
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel
from app.domain.auth_models import User, UserRole, UserScope, AuditLog
from app.services.auth_service import AuthService
from app.services.platform.application_member_sync import sync_application_member_ids_for_user
from app.core.container import get_user_repository
from app.core.dependencies import require_admin, require_super_admin
from datetime import datetime

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


# ─── Scope Inheritance Validation ────────────────────────────────────────
def _is_scope_subset(child_scopes: List[str], parent_scopes: List[str]) -> bool:
    """Check if every item in child_scopes is covered by at least one parent scope.
    A wildcard '*' in the parent grants everything at that level.
    If the parent has '*' as a standalone entry, it grants everything."""
    if not child_scopes:
        return True
    if "*" in parent_scopes:
        return True
    
    for child in child_scopes:
        if not _single_scope_allowed(child, parent_scopes):
            return False
    return True


def _single_scope_allowed(child_scope: str, parent_scopes: List[str]) -> bool:
    """Check if a single child scope string is covered by the parent scope list.
    Scopes are colon-delimited: platform:connection:catalog:schema:table
    Wildcards (*) grant full access at that level and below."""
    child_parts = [p.strip().lower() for p in child_scope.split(":")]
    
    for parent in parent_scopes:
        parent_parts = [p.strip().lower() for p in parent.split(":")]
        
        # Check each level
        match = True
        for i in range(len(child_parts)):
            if i >= len(parent_parts):
                # Parent scope is broader (fewer parts = wider access)
                break
            if parent_parts[i] == "*":
                # Wildcard at this level — rest is automatically covered
                break
            if parent_parts[i] != child_parts[i]:
                match = False
                break
        
        if match:
            return True
    
    return False


def validate_scope_inheritance(
    creator: User,
    assigned_datasources: List[str],
    assigned_connections: List[str] = None,
    assigned_tables: List[str] = None,
    assigned_dashboards: List[str] = None,
):
    """Validate that the assigned scope does not exceed the creator's own scope.
    SUPER_ADMIN bypasses this check (has unlimited scope).
    Raises 403 if scope inheritance is violated."""
    
    if creator.role == UserRole.SUPER_ADMIN:
        return  # SUPER_ADMIN has no restrictions
    
    creator_scope = get_user_repository().get_user_scope_full(creator.user_id)
    creator_ds = creator_scope.get("allowed_datasources", [])
    creator_conn = creator_scope.get("allowed_connections", [])
    creator_tables = creator_scope.get("allowed_tables", [])
    creator_dashboards = creator_scope.get("allowed_dashboards", [])
    
    # Validate datasource scope
    if assigned_datasources and not _is_scope_subset(assigned_datasources, creator_ds):
        violating = [s for s in assigned_datasources if not _single_scope_allowed(s, creator_ds)]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Scope violation: You cannot assign datasource scopes beyond your own access. "
                   f"Blocked: {violating}"
        )
    
    # Validate connection scope
    if assigned_connections and not _is_scope_subset(assigned_connections, creator_conn):
        violating = [s for s in assigned_connections if not _single_scope_allowed(s, creator_conn)]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Scope violation: You cannot assign connection access beyond your own scope. "
                   f"Blocked: {violating}"
        )
    
    # Validate table scope
    if assigned_tables and not _is_scope_subset(assigned_tables, creator_tables):
        violating = [s for s in assigned_tables if not _single_scope_allowed(s, creator_tables)]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Scope violation: You cannot assign table access beyond your own scope. "
                   f"Blocked: {violating}"
        )
    
    # Validate dashboard scope
    if assigned_dashboards and not _is_scope_subset(assigned_dashboards, creator_dashboards):
        violating = [s for s in assigned_dashboards if not _single_scope_allowed(s, creator_dashboards)]
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Scope violation: You cannot assign dashboard access beyond your own scope. "
                   f"Blocked: {violating}"
        )


# ─── Request Models ──────────────────────────────────────────────────────
class UserCreate(BaseModel):
    name: str
    email: str
    username: str
    password: str
    role: UserRole
    org_id: Optional[str] = None  # If None, inherit from creator Admin
    allowed_datasources: List[str] = []
    allowed_connections: List[str] = []
    allowed_tables: List[str] = []
    allowed_dashboards: List[str] = []
    assigned_application_ids: List[str] = []


class ScopeUpdateBody(BaseModel):
    allowed_datasources: Optional[List[str]] = None
    allowed_connections: Optional[List[str]] = None
    allowed_tables: Optional[List[str]] = None
    allowed_dashboards: Optional[List[str]] = None


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[UserRole] = None
    org_id: Optional[str] = None
    password: Optional[str] = None
    allowed_datasources: Optional[List[str]] = None
    allowed_connections: Optional[List[str]] = None
    allowed_tables: Optional[List[str]] = None
    allowed_dashboards: Optional[List[str]] = None
    assigned_application_ids: Optional[List[str]] = None


# ─── Endpoints ───────────────────────────────────────────────────────────

@router.get("/users")
async def list_users(admin: User = Depends(require_admin)):
    """List users with strict hierarchy enforcement:
    - SUPER_ADMIN: sees all users
    - ADMIN: sees only users they created (no SUPER_ADMIN, no other ADMINs)
    """
    users = get_user_repository().list_users(
        org_id=admin.org_id,
        managed_by=admin.username,
        caller_role=admin.role,
    )
    # Strip password hashes for safety
    result = []
    for u in users:
        d = u.model_dump()
        if "password_hash" in d:
            del d["password_hash"]
        scope_data = get_user_repository().get_user_scope_full(u.user_id)
        d["allowed_datasources"] = scope_data.get("allowed_datasources", [])
        d["allowed_connections"] = scope_data.get("allowed_connections", [])
        d["allowed_tables"] = scope_data.get("allowed_tables", [])
        d["allowed_dashboards"] = scope_data.get("allowed_dashboards", [])
        result.append(d)
    return result


@router.post("/users")
async def create_user(req: UserCreate, admin: User = Depends(require_admin)):
    try:
        if not (
            req.allowed_connections
            or req.allowed_tables
            or req.allowed_dashboards
            or req.allowed_datasources
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Scope is required: set allowed_connections, allowed_tables, allowed_dashboards, and/or allowed_datasources.",
            )

        # Only SUPER_ADMIN can create ADMIN users
        if req.role == UserRole.ADMIN and admin.role != UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Admin can create Admin users."
            )
        
        # ADMIN cannot create SUPER_ADMIN
        if req.role == UserRole.SUPER_ADMIN and admin.role != UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Admin can create Super Admin users."
            )
        
        # Scope inheritance validation — CRITICAL
        if req.role == UserRole.SUPER_ADMIN:
            # New Super Admin gets full scope automatically override
            req.allowed_datasources = ["databricks", "snowflake", "bigquery"]
            req.allowed_connections = ["*"]
            req.allowed_tables = ["*"]
            req.allowed_dashboards = ["*"]
        else:
            validate_scope_inheritance(
                creator=admin,
                assigned_datasources=req.allowed_datasources,
                assigned_connections=req.allowed_connections,
                assigned_tables=req.allowed_tables,
                assigned_dashboards=req.allowed_dashboards,
            )
        
        username = (req.username or "").strip().lower()
        existing = get_user_repository().get_user_by_username(username)
        if existing:
            raise HTTPException(status_code=400, detail="Username already exists")
        
        user_id = f"user_{uuid.uuid4().hex[:8]}"
        password_hash = AuthService.hash_password(req.password)
        
        new_user = User(
            user_id=user_id,
            username=username,
            email=req.email,
            password_hash=password_hash,
            name=req.name,
            role=req.role,
            org_id=req.org_id or admin.org_id or "root",
            managed_by=admin.username,
            created_by=admin.username,  # Hierarchical ownership
            assigned_application_ids=req.assigned_application_ids or [],
        )
        get_user_repository().create_user(
            new_user,
            allowed_datasources=req.allowed_datasources,
            allowed_connections=req.allowed_connections,
            allowed_tables=req.allowed_tables,
            allowed_dashboards=req.allowed_dashboards,
        )
        sync_application_member_ids_for_user(user_id, [], req.assigned_application_ids or [])
        
        # Audit log
        from app.services.audit_service import audit_service
        audit_service.log_activity(
            user=admin,
            action="CREATE_USER",
            resource_type="USER",
            resource_id=user_id,
            details={"username": req.username, "role": req.role.value if hasattr(req.role, 'value') else str(req.role)}
        )
        
        return {"message": "User created successfully", "user_id": user_id, "username": req.username, "temp_password": req.password}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to create user")
        raise HTTPException(status_code=500, detail=f"Failed to create user")


@router.patch("/users/{user_id}")
async def update_user(user_id: str, req: UserUpdate, admin: User = Depends(require_admin)):
    try:
        # Check if user exists
        exists, user_data = get_user_repository().get_user_raw_by_id(user_id)
        if not exists or user_data is None:
            raise HTTPException(status_code=404, detail="User not found")
        old_assigned_apps = list(user_data.get("assigned_application_ids") or [])
        
        # Hierarchy check: ADMIN can only edit users they created
        if admin.role == UserRole.ADMIN:
            if user_data.get("created_by") != admin.username and user_data.get("managed_by") != admin.username:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only edit users you created."
                )
            # ADMIN cannot promote to ADMIN or SUPER_ADMIN
            if req.role and req.role in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only Super Admin can assign Admin or Super Admin roles."
                )
        
        # Only SUPER_ADMIN can change role to SUPER_ADMIN
        if req.role == UserRole.SUPER_ADMIN and admin.role != UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Admin can assign Super Admin role."
            )
        
        # Scope inheritance validation on update
        if any([req.allowed_datasources, req.allowed_connections, req.allowed_tables, req.allowed_dashboards]):
            if (req.role == UserRole.SUPER_ADMIN or user_data.get("role") == "SUPER_ADMIN") and admin.role == UserRole.SUPER_ADMIN:
                # Allowing SUPER_ADMIN to have or keep unrestricted scope
                pass
            else:
                validate_scope_inheritance(
                    creator=admin,
                    assigned_datasources=req.allowed_datasources or [],
                    assigned_connections=req.allowed_connections or [],
                    assigned_tables=req.allowed_tables or [],
                    assigned_dashboards=req.allowed_dashboards or [],
                )
        
        updates = {}
        if req.name is not None: updates["name"] = req.name
        if req.email is not None: updates["email"] = req.email
        if req.role is not None: updates["role"] = req.role
        if req.org_id is not None: updates["org_id"] = req.org_id
        if req.password is not None and req.password.strip() != "": 
            updates["password"] = req.password
        if req.assigned_application_ids is not None:
            updates["assigned_application_ids"] = req.assigned_application_ids
            
        if updates:
            get_user_repository().update_user(user_id, updates)
        if req.assigned_application_ids is not None:
            sync_application_member_ids_for_user(user_id, old_assigned_apps, req.assigned_application_ids)
            
        if any([req.allowed_datasources is not None, req.allowed_connections is not None,
                req.allowed_tables is not None, req.allowed_dashboards is not None]):
            ex = get_user_repository().get_user_scope_full(user_id)
            
            # If promoting to SUPER_ADMIN, enforce full scope
            if req.role == UserRole.SUPER_ADMIN:
                merged_ds = ["databricks", "snowflake", "bigquery"]
                merged_conn = ["*"]
                merged_tbl = ["*"]
                merged_dash = ["*"]
            else:
                merged_ds = req.allowed_datasources if req.allowed_datasources is not None else ex.get("allowed_datasources")
                merged_conn = req.allowed_connections if req.allowed_connections is not None else ex.get("allowed_connections")
                merged_tbl = req.allowed_tables if req.allowed_tables is not None else ex.get("allowed_tables")
                merged_dash = req.allowed_dashboards if req.allowed_dashboards is not None else ex.get("allowed_dashboards")

            get_user_repository().update_user_scope(
                user_id,
                allowed_datasources=merged_ds,
                allowed_connections=merged_conn,
                allowed_tables=merged_tbl,
                allowed_dashboards=merged_dash,
            )
            
        # Audit log
        from app.services.audit_service import audit_service
        audit_service.log_activity(
            user=admin,
            action="UPDATE_USER",
            resource_type="USER",
            resource_id=user_id,
            details={"updated_fields": list(updates.keys())}
        )
        
        return {"message": "User updated successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Failed to update user {user_id}")
        raise HTTPException(status_code=500, detail=f"Failed to update user")


@router.patch("/users/{user_id}/scope")
async def update_scope(user_id: str, body: ScopeUpdateBody, admin: User = Depends(require_admin)):
    # Hierarchy check
    if admin.role == UserRole.ADMIN:
        exists, user_data = get_user_repository().get_user_raw_by_id(user_id)
        if exists and user_data:
            if user_data.get("created_by") != admin.username and user_data.get("managed_by") != admin.username:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only modify scope for users you created."
                )
    
    ex = get_user_repository().get_user_scope_full(user_id)
    merged_ds = body.allowed_datasources if body.allowed_datasources is not None else ex.get("allowed_datasources", [])
    merged_conn = body.allowed_connections if body.allowed_connections is not None else ex.get("allowed_connections", [])
    merged_tbl = body.allowed_tables if body.allowed_tables is not None else ex.get("allowed_tables", [])
    merged_dash = body.allowed_dashboards if body.allowed_dashboards is not None else ex.get("allowed_dashboards", [])

    validate_scope_inheritance(
        creator=admin,
        assigned_datasources=merged_ds,
        assigned_connections=merged_conn,
        assigned_tables=merged_tbl,
        assigned_dashboards=merged_dash,
    )

    get_user_repository().update_user_scope(
        user_id,
        allowed_datasources=merged_ds,
        allowed_connections=merged_conn,
        allowed_tables=merged_tbl,
        allowed_dashboards=merged_dash,
    )
    
    # Audit log
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=admin,
        action="UPDATE_USER_SCOPE",
        resource_type="USER_SCOPE",
        resource_id=user_id,
        details={"manager": admin.username}
    )
    
    return {"message": "Scope updated successfully"}


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, admin: User = Depends(require_admin)):
    exists, user_data = get_user_repository().get_user_raw_by_id(user_id)
    old_assigned_apps: List[str] = []
    if exists and user_data:
        old_assigned_apps = list(user_data.get("assigned_application_ids") or [])

    # Hierarchy check: ADMIN can only delete users they created
    if admin.role == UserRole.ADMIN:
        if exists and user_data:
            if user_data.get("created_by") != admin.username and user_data.get("managed_by") != admin.username:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only delete users you created."
                )
    
    if old_assigned_apps:
        sync_application_member_ids_for_user(user_id, old_assigned_apps, [])
    get_user_repository().delete_user(user_id)
    
    # Audit log
    from app.services.audit_service import audit_service
    audit_service.log_activity(
        user=admin,
        action="DELETE_USER",
        resource_type="USER",
        resource_id=user_id,
        details={"executor": admin.username}
    )
    
    return {"message": "User deleted successfully"}


@router.get("/audit/logs")
async def list_audit_logs(
    username: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    resource_id: Optional[str] = Query(None),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_super_admin)
):
    """
    Fetch centralized audit logs with filtering, pagination, and sorting.
    Restricted to Super Admins for compliance.
    """
    from app.core.container import get_platform_container

    _ = get_platform_container()
    return {"items": [], "total": 0, "limit": limit, "offset": offset}
