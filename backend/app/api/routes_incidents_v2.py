from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.core.dependencies import get_current_user, require_admin
from app.domain.auth_models import User
from app.domain.incident_models import (
    ActivityType,
    Incident,
    IncidentAssignRequest,
    IncidentCommentRequest,
    IncidentCreate,
    IncidentPreview,
    IncidentPreviewRequest,
    IncidentStatus,
    IncidentStatusRequest,
    IncidentUpdate,
    IncidentWorkNoteRequest,
    Severity,
)
from app.services.incident_service_v2 import DuplicateIncidentError, incident_service_v2
from app.services.platform.application_service import application_service
from app.services.rbac_scope_service import RbacScopeService

router = APIRouter(prefix="/incidents/v2", tags=["incidents-v2"])


def _resolve_connection_scope(current_user: User, requested: list[str] | None) -> list[str] | None:
    requested_ids = [cid.strip() for cid in requested or [] for cid in str(cid).split(",") if cid.strip()]
    if RbacScopeService.is_super_admin(current_user):
        return requested_ids or None

    allowed = RbacScopeService.get_allowed_connections(current_user)
    if allowed is None:
        return requested_ids or None
    if requested_ids:
        requested_set = set(requested_ids)
        return [cid for cid in allowed if cid in requested_set]
    return allowed


def _assert_incident_visible(current_user: User, incident: Incident) -> None:
    if RbacScopeService.is_super_admin(current_user):
        return
    if not RbacScopeService.connection_allowed(current_user, incident.datasource, incident.connection_id, None):
        from app.services.audit_service import audit_service
        audit_service.log_access_denied(current_user, "INCIDENT", incident.incident_id)
        raise HTTPException(status_code=403, detail="Access denied for this incident.")
    if not RbacScopeService.table_allowed(current_user, incident.datasource, incident.connection_id, None, incident.table_name):
        from app.services.audit_service import audit_service
        audit_service.log_access_denied(current_user, "INCIDENT", incident.incident_id)
        raise HTTPException(status_code=403, detail="Access denied for this incident.")
    if getattr(current_user, "role", None) == "USER":
        team_ids = set(getattr(current_user, "team_ids", []) or [])
        if incident.team_id and team_ids and incident.team_id not in team_ids:
            from app.services.audit_service import audit_service
            audit_service.log_access_denied(current_user, "INCIDENT", incident.incident_id)
            raise HTTPException(status_code=403, detail="Access denied for this incident.")


def _assert_incident_operator(current_user: User, incident: Incident) -> None:
    if RbacScopeService.is_super_admin(current_user) or getattr(current_user, "role", None) in {"ADMIN", "SUPER_ADMIN"}:
        return

    team_ids = set(getattr(current_user, "team_ids", []) or [])
    user_id = getattr(current_user, "user_id", None)
    username = getattr(current_user, "username", None)

    is_assigned_user = bool(
        (incident.assigned_user_id and user_id and incident.assigned_user_id == user_id)
        or (incident.assigned_user and username and incident.assigned_user == username)
    )
    is_team_member = bool(incident.team_id and incident.team_id in team_ids)
    if is_assigned_user or is_team_member:
        return

    from app.services.audit_service import audit_service
    audit_service.log_access_denied(current_user, "INCIDENT", incident.incident_id)
    raise HTTPException(status_code=403, detail="You do not have permission to operate this incident.")


def _assert_admin_role(current_user: User) -> None:
    if RbacScopeService.is_super_admin(current_user) or getattr(current_user, "role", None) in {"ADMIN", "SUPER_ADMIN"}:
        return
    raise HTTPException(status_code=403, detail="Administrative permissions are required for this action.")


@router.get("/assignable-users", response_model=List[dict])
async def list_assignable_users(
    connection_id: str = Query(..., min_length=1),
    app_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    if not RbacScopeService.connection_allowed(current_user, "", connection_id, None):
        raise HTTPException(status_code=403, detail="Access denied for this connection.")
    users = incident_service_v2.list_assignable_users(connection_id=connection_id, app_id=app_id)
    return [u.model_dump(mode="json") for u in users]


@router.post("/preview", response_model=IncidentPreview)
async def preview_incident_creation(
    request: IncidentPreviewRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return incident_service_v2.preview_incident(
            request,
            severity_override_allowed=getattr(current_user, "role", None) in {"ADMIN", "SUPER_ADMIN"},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("", response_model=List[Incident])
@router.get("/", response_model=List[Incident])
async def list_incidents(
    connection_ids: Optional[List[str]] = Query(None),
    status_filter: Optional[IncidentStatus] = Query(None, alias="status"),
    severity: Optional[Severity] = Query(None),
    app: Optional[str] = Query(None),
    app_id: Optional[str] = Query(None),
    team: Optional[str] = Query(None),
    team_id: Optional[str] = Query(None),
    assigned_team_id: Optional[str] = Query(None),
    table: Optional[str] = Query(None),
    assignee: Optional[str] = Query(None),
    assigned_user: Optional[str] = Query(None),
    sla: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    time_range: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
):
    scoped_ids = _resolve_connection_scope(current_user, connection_ids)
    # Only return empty if they EXPLICITLY requested connections and none were allowed.
    # If they didn't request any, we proceed with scoped_ids (which might be None or a specific list)
    # and let the memory filter handle datasource-level access.
    if connection_ids and not scoped_ids and not RbacScopeService.is_super_admin(current_user):
        return []

    incidents = incident_service_v2.list_incidents(
        connection_ids=scoped_ids,
        status=status_filter,
        severity=severity,
        app_id=app_id,
        app=app,
        team_id=team_id,
        team=team,
        assigned_team_id=assigned_team_id,
        table=table,
        assignee=assignee,
        assigned_user=assigned_user,
        sla=sla,
        search=search,
        time_range=time_range,
        limit=limit,
    )
    if RbacScopeService.is_super_admin(current_user):
        return incidents
    return [
        incident
        for incident in incidents
        if RbacScopeService.connection_allowed(current_user, incident.datasource, incident.connection_id, None)
        and RbacScopeService.table_allowed(current_user, incident.datasource, incident.connection_id, None, incident.table_name)
        # Align with _assert_incident_visible: USER with team_ids may view incidents with no team_id;
        # the old list filter required team_id in team_ids, which hid team-less incidents (detail still allowed them).
        and (
            current_user.role != "USER"
            or not (getattr(current_user, "team_ids", None) or [])
            or not incident.team_id
            or incident.team_id in (current_user.team_ids or [])
        )
    ]


@router.get("/{incident_id}", response_model=Incident)
async def get_incident(incident_id: str, current_user: User = Depends(get_current_user)):
    incident = incident_service_v2.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, incident)
    incident_service_v2.add_activity(incident_id, ActivityType.VIEWED, current_user.username, "Incident viewed.")
    incident_service_v2.log_audit(current_user, "VIEWED", incident, {"status": incident.status, "team_id": incident.team_id})
    return incident_service_v2.get_incident(incident_id) or incident


@router.post("", response_model=Incident, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=Incident, status_code=status.HTTP_201_CREATED)
async def create_incident(
    request: IncidentCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    try:
        incident = incident_service_v2.create_incident(request, current_user.username)
        if incident.app_id:
            background_tasks.add_task(application_service.compute_application_health, incident.app_id, incident.connection_id)
        incident_service_v2.log_audit(
            current_user,
            "CREATED",
            incident,
            {
                "source": incident.source,
                "team_id": incident.team_id,
                "assigned_user": incident.assigned_user,
                "severity": incident.severity,
                "sla_status": incident.sla_status,
            },
        )
        return incident
    except DuplicateIncidentError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "incident": exc.incident.model_dump(mode="json")})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to create incident: {exc}")


@router.put("/{incident_id}", response_model=Incident)
async def put_incident(
    incident_id: str,
    request: IncidentUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    return await _update_incident(incident_id, request, background_tasks, current_user)


@router.patch("/{incident_id}", response_model=Incident)
async def patch_incident(
    incident_id: str,
    request: IncidentUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    return await _update_incident(incident_id, request, background_tasks, current_user)


async def _update_incident(
    incident_id: str,
    request: IncidentUpdate,
    background_tasks: BackgroundTasks,
    current_user: User,
) -> Incident:
    current = incident_service_v2.get_incident(incident_id)
    if not current:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, current)
    fields = set(request.model_dump(exclude_unset=True).keys())
    if fields and fields.issubset({"status"}):
        _assert_incident_operator(current_user, current)
    else:
        _assert_admin_role(current_user)
    try:
        updated = incident_service_v2.update_incident(incident_id, request, current_user.username)
        if not updated:
            raise HTTPException(status_code=404, detail="Incident not found")
        if updated.app_id:
            background_tasks.add_task(application_service.compute_application_health, updated.app_id, updated.connection_id)
        incident_service_v2.log_audit(current_user, "UPDATED", updated, {"fields": list(request.model_dump(exclude_unset=True).keys())})
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{incident_id}/assign", response_model=Incident)
async def assign_incident(
    incident_id: str,
    request: IncidentAssignRequest,
    current_user: User = Depends(require_admin),
):
    current = incident_service_v2.get_incident(incident_id)
    if not current:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, current)
    try:
        updated = incident_service_v2.assign_incident(
            incident_id,
            team_id=request.team_id,
            assigned_user=request.assigned_user,
            user=current_user.username,
        )
        if updated:
            incident_service_v2.log_audit(current_user, "ASSIGNED", updated, {"team_id": updated.team_id, "assigned_user": updated.assigned_user})
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{incident_id}/status", response_model=Incident)
async def change_status(
    incident_id: str,
    request: IncidentStatusRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    current = incident_service_v2.get_incident(incident_id)
    if not current:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, current)
    _assert_incident_operator(current_user, current)
    try:
        updated = incident_service_v2.change_status(incident_id, request.status, user=current_user.username)
        if updated and updated.app_id:
            background_tasks.add_task(application_service.compute_application_health, updated.app_id, updated.connection_id)
        if updated:
            incident_service_v2.log_audit(current_user, "STATUS_CHANGE", updated, {"status": updated.status})
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{incident_id}/comment", response_model=Incident)
async def add_comment(
    incident_id: str,
    request: IncidentCommentRequest,
    current_user: User = Depends(get_current_user),
):
    current = incident_service_v2.get_incident(incident_id)
    if not current:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, current)
    _assert_incident_operator(current_user, current)
    updated = incident_service_v2.add_comment(incident_id, current_user.username, request.comment)
    if updated:
        incident_service_v2.log_audit(current_user, "COMMENT", updated, {"comment": request.comment})
    return updated


@router.post("/{incident_id}/work-note", response_model=Incident)
async def add_work_note(
    incident_id: str,
    request: IncidentWorkNoteRequest,
    current_user: User = Depends(get_current_user),
):
    current = incident_service_v2.get_incident(incident_id)
    if not current:
        raise HTTPException(status_code=404, detail="Incident not found")
    _assert_incident_visible(current_user, current)
    _assert_incident_operator(current_user, current)
    updated = incident_service_v2.add_work_note(incident_id, current_user.username, request.note)
    if updated:
        incident_service_v2.log_audit(current_user, "WORK_NOTE", updated, {"note": request.note})
    return updated
