import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query

from app.domain.auth_models import User
from app.domain.observability_models import Team, TeamCreate, TeamUpdate, TeamMetrics
from app.core.container import get_app_repository, get_team_repository, get_user_repository
from app.core.dependencies import get_current_user, require_super_admin
from app.services.audit_service import audit_service
from app.services.team_service import team_service
from app.services.rbac_scope_service import RbacScopeService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/teams", tags=["teams"])

@router.get("", response_model=List[Dict[str, Any]])
async def list_teams(
    connection_ids: Optional[List[str]] = Query(None),
    current_user: User = Depends(get_current_user)
):
    """
    List teams with strict connection scoping.
    USER / ADMIN -> teams on allowed connections where they are a member.
    SUPER_ADMIN -> all teams in scope (full hub / admin management).
    """
    active_ids = connection_ids
    if not active_ids:
        active_ids = RbacScopeService.get_allowed_connections(current_user)

    teams = get_team_repository().list_teams(connection_ids=active_ids)

    if not RbacScopeService.is_super_admin(current_user):
        uid = (current_user.user_id or "").strip()
        if uid:
            teams = [t for t in teams if uid in (t.member_ids or [])]

    # Enrich with metrics for the list view
    results = []
    for t in teams:
        metrics = team_service.compute_team_metrics(t.team_id)
        results.append({
            **t.model_dump(),
            "metrics": metrics.model_dump()
        })
    return results

@router.post("", response_model=Team)
async def create_team(
    body: TeamCreate,
    current_user: User = Depends(require_super_admin)
):
    # 1. Validate connection access
    if not RbacScopeService.connection_allowed(current_user, "any", body.connection_id, None):
        raise HTTPException(status_code=403, detail="Not authorized to create teams for this connection")

    team_id = f"team_{uuid.uuid4().hex[:8]}"
    team = Team(
        team_id=team_id,
        name=body.name,
        description=body.description,
        connection_id=body.connection_id,
        member_ids=body.member_ids,
        app_ids=body.app_ids,
        tags=body.tags,
        allowed_connections=body.allowed_connections,
        allowed_tables=body.allowed_tables,
        allowed_dashboards=body.allowed_dashboards,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    created = get_team_repository().create_team(team)
    
    # 2. Update users' team_ids
    users_store = get_user_repository()
    for uid in body.member_ids:
        users_store.add_user_to_team(uid, team_id)

    # 3. Update apps' team_owner_id
    apps = get_app_repository()
    for aid in body.app_ids:
        apps.update_app(aid, {"team_owner_id": team_id})

    audit_service.log_activity(
        user=current_user,
        action="CREATE_TEAM",
        resource_type="TEAM",
        resource_id=team_id,
        details={"name": body.name, "connection_id": body.connection_id}
    )
    
    return created

@router.get("/{team_id}", response_model=Dict[str, Any])
async def get_team_detail(team_id: str, current_user: User = Depends(get_current_user)):
    team = get_team_repository().get_team(team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
        
    # Check connection access
    if not RbacScopeService.connection_allowed(current_user, "any", team.connection_id, None):
        raise HTTPException(status_code=403, detail="Access denied to this team's connection")

    uid = (current_user.user_id or "").strip()
    if not RbacScopeService.is_super_admin(current_user) and uid and uid not in (team.member_ids or []):
        raise HTTPException(status_code=403, detail="You are not a member of this team")

    metrics = team_service.compute_team_metrics(team_id)
    users_store = get_user_repository()
    members_preview: List[Dict[str, Any]] = []
    for uid in team.member_ids:
        row = users_store.get_member_preview(uid)
        if row:
            members_preview.append(row)
        else:
            members_preview.append(
                {"user_id": uid, "username": uid, "name": None, "email": None, "role": None}
            )
    return {
        **team.model_dump(),
        "metrics": metrics.model_dump(),
        "members_preview": members_preview,
    }

@router.put("/{team_id}", response_model=Team)
async def update_team(
    team_id: str,
    body: TeamUpdate,
    current_user: User = Depends(require_super_admin)
):
    team = get_team_repository().get_team(team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    # Check connection access
    if not RbacScopeService.connection_allowed(current_user, "any", team.connection_id, None):
        raise HTTPException(status_code=403, detail="Access denied to this team's connection")

    updates = body.model_dump(exclude_unset=True)
    
    # Handle member changes
    if "member_ids" in updates:
        users_store = get_user_repository()
        old_members = set(team.member_ids)
        new_members = set(updates["member_ids"])
        
        # Remove from old
        for uid in old_members - new_members:
            users_store.remove_user_from_team(uid, team_id)
        # Add to new
        for uid in new_members - old_members:
            users_store.add_user_to_team(uid, team_id)

    # Handle app changes
    if "app_ids" in updates:
        apps = get_app_repository()
        old_apps = set(team.app_ids)
        new_apps = set(updates["app_ids"])
        
        # Unlink old
        for aid in old_apps - new_apps:
            apps.update_app(aid, {"team_owner_id": None})
        # Link new
        for aid in new_apps - old_apps:
            apps.update_app(aid, {"team_owner_id": team_id})

    updated = get_team_repository().update_team(team_id, updates)
    
    audit_service.log_activity(
        user=current_user,
        action="UPDATE_TEAM",
        resource_type="TEAM",
        resource_id=team_id,
        details={"updated_fields": list(updates.keys())}
    )
    
    return updated

@router.delete("/{team_id}")
async def delete_team(team_id: str, current_user: User = Depends(require_super_admin)):
    team = get_team_repository().get_team(team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    # Unlink members
    users_store = get_user_repository()
    for uid in team.member_ids:
        users_store.remove_user_from_team(uid, team_id)

    # Unlink apps
    apps = get_app_repository()
    for aid in team.app_ids:
        apps.update_app(aid, {"team_owner_id": None})

    get_team_repository().delete_team(team_id)
    
    audit_service.log_activity(
        user=current_user,
        action="DELETE_TEAM",
        resource_type="TEAM",
        resource_id=team_id,
        details={}
    )
    
    return {"message": "Team deleted successfully"}
