"""Incident management, ownership assignment, investigation, remediation & audit routes (/api/incidents/v2)."""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.domain.incident_models import (
    Incident,
    IncidentAssignRequest,
    IncidentCommentRequest,
    IncidentCreate,
    IncidentPreview,
    IncidentPreviewRequest,
    IncidentStatus,
    IncidentUpdate,
    IncidentWorkNoteRequest,
    UserRoutingOption,
)
from app.services.incident_service_v2 import DuplicateIncidentError, incident_service_v2
from app.services.rbac_scope_service import RbacScopeService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/incidents/v2", tags=["incidents"])


class IncidentRemediationRequest(BaseModel):
    remediation_action: str = Field(..., min_length=1, description="Root cause & remediation summary")
    status: Optional[IncidentStatus] = None
    work_note: Optional[str] = None


def _ensure_table_access(user: User, datasource: str, connection_id: str | None, table_name: str) -> None:
    if RbacScopeService.is_super_admin(user):
        return
    if not RbacScopeService.table_allowed(user, datasource, connection_id, None, table_name):
        raise HTTPException(
            status_code=403,
            detail=f"Access to {datasource} table '{table_name}' is not allowed.",
        )


def _require_incident_access(incident_id: str, user: User) -> Incident:
    inc = incident_service_v2.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    _ensure_table_access(user, inc.datasource, inc.connection_id, inc.table_name)
    return inc


@router.get("")
def list_incidents(
    connection_id: str | None = Query(None),
    status: str | None = Query(None),
    severity: str | None = Query(None),
    table_name: str | None = Query(None),
    datasource: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if connection_id and connection_id != "all":
        filters["connection_id"] = connection_id
    if status and status != "ALL":
        filters["status"] = status.upper()
    if severity and severity != "ALL":
        filters["severity"] = severity.upper()
    if table_name:
        filters["table_name"] = table_name
    if datasource:
        filters["datasource"] = datasource.lower()

    items = incident_service_v2.list_incidents(**filters)
    if not RbacScopeService.is_super_admin(current_user):
        items = [
            inc
            for inc in items
            if RbacScopeService.table_allowed(
                current_user, inc.datasource, inc.connection_id, None, inc.table_name
            )
        ]

    items.sort(key=lambda i: i.updated_at or i.created_at, reverse=True)
    items = items[:limit]
    return {
        "items": [inc.model_dump(mode="json") for inc in items],
        "count": len(items),
    }


@router.get("/assignable-users")
def list_assignable_users(
    connection_id: str = Query("workspace-native"),
    app_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> list[UserRoutingOption]:
    users = incident_service_v2.list_assignable_users(
        connection_id=connection_id,
        app_id=app_id,
    )
    usernames = {u.username.casefold() for u in users if u.username}
    if current_user.username and current_user.username.casefold() not in usernames:
        users.insert(
            0,
            UserRoutingOption(
                user_id=current_user.user_id,
                username=current_user.username,
                name=current_user.name or current_user.username,
                email=current_user.email,
            ),
        )
    return users


@router.get("/audit")
def list_incident_and_alert_audit(
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return traceable audit entries from audit.audit_logs (fallback to incident timelines)."""
    rows: list[dict[str, Any]] = []
    try:
        from app.providers.databricks.delta_store import DatabricksDeltaStore

        docs = DatabricksDeltaStore("audit", "audit_logs", key_column="audit_id").list()
        for doc in docs:
            obj_type = str(doc.get("object_type") or doc.get("resource_type") or "").upper()
            if obj_type in {"INCIDENT", "ALERT_POLICY", "DQ_ACTION", "DQ_RULE", "TABLE_EXECUTION", ""}:
                rows.append({
                    "audit_id": doc.get("audit_id") or "",
                    "username": doc.get("username") or "SYSTEM",
                    "action": doc.get("action") or "",
                    "object_type": obj_type or "AUDIT",
                    "object_id": doc.get("object_id") or "",
                    "details": doc.get("details") or "",
                    "timestamp": doc.get("timestamp") or doc.get("event_timestamp") or "",
                })
    except Exception as exc:
        logger.debug("[incidents-audit] delta audit_logs query skipped: %s", exc)

    if not rows:
        for inc in incident_service_v2.list_incidents(limit=limit):
            if not RbacScopeService.is_super_admin(current_user) and not RbacScopeService.table_allowed(
                current_user, inc.datasource, inc.connection_id, None, inc.table_name
            ):
                continue
            for evt in inc.activity_timeline or []:
                rows.append({
                    "audit_id": f"{inc.incident_id}-{evt.timestamp.isoformat()}",
                    "username": evt.user,
                    "action": str(evt.type),
                    "object_type": "INCIDENT",
                    "object_id": inc.incident_id,
                    "details": f"{inc.table_name}: {evt.detail or ''}",
                    "timestamp": evt.timestamp.isoformat(),
                })

    rows.sort(key=lambda r: str(r.get("timestamp") or ""), reverse=True)
    return {"items": rows[:limit]}


@router.post("/preview", response_model=IncidentPreview)
def preview_incident(
    body: IncidentPreviewRequest,
    current_user: User = Depends(get_current_user),
) -> IncidentPreview:
    _ensure_table_access(current_user, body.datasource, body.connection_id, body.table_name)
    try:
        return incident_service_v2.preview_incident(
            body,
            severity_override_allowed=RbacScopeService.is_super_admin(current_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{incident_id}")
def get_incident(
    incident_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    inc = _require_incident_access(incident_id, current_user)
    return inc.model_dump(mode="json")


@router.post("")
def create_incident(
    body: IncidentCreate,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _ensure_table_access(current_user, body.datasource, body.connection_id, body.table_name)
    try:
        created = incident_service_v2.create_incident(body, creator=current_user.username)
        incident_service_v2.log_audit(
            current_user,
            "CREATE_INCIDENT",
            created,
            {"table_name": created.table_name, "severity": str(created.severity), "team_id": created.team_id},
        )
        return created.model_dump(mode="json")
    except DuplicateIncidentError as dup:
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(dup),
                "duplicate_incident": dup.incident.model_dump(mode="json"),
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/{incident_id}")
def update_incident(
    incident_id: str,
    body: IncidentUpdate,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_incident_access(incident_id, current_user)
    try:
        updated = incident_service_v2.update_incident(incident_id, body, user=current_user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    incident_service_v2.log_audit(
        current_user,
        "UPDATE_INCIDENT",
        updated,
        body.model_dump(exclude_unset=True, mode="json"),
    )
    return updated.model_dump(mode="json")


@router.post("/{incident_id}/assign")
def assign_incident(
    incident_id: str,
    body: IncidentAssignRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_incident_access(incident_id, current_user)
    try:
        updated = incident_service_v2.assign_incident(
            incident_id,
            team_id=body.team_id,
            assigned_user=body.assigned_user or body.assigned_user_id,
            user=current_user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    incident_service_v2.log_audit(
        current_user,
        "ASSIGN_INCIDENT",
        updated,
        {"team_id": updated.team_id, "assigned_user": updated.assigned_user},
    )
    return updated.model_dump(mode="json")


@router.post("/{incident_id}/remediate")
def record_incident_remediation(
    incident_id: str,
    body: IncidentRemediationRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_incident_access(incident_id, current_user)
    patch_payload = IncidentUpdate(
        fix_explanation=body.remediation_action.strip(),
        status=body.status,
    )
    try:
        updated = incident_service_v2.update_incident(
            incident_id,
            patch_payload,
            user=current_user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    if body.work_note and body.work_note.strip():
        updated = incident_service_v2.add_work_note(
            incident_id,
            current_user.username,
            f"[Remediation] {body.work_note.strip()}",
        ) or updated

    incident_service_v2.log_audit(
        current_user,
        "REMEDIATE_INCIDENT",
        updated,
        {
            "remediation_action": body.remediation_action.strip(),
            "status": str(updated.status),
        },
    )
    return updated.model_dump(mode="json")


@router.post("/{incident_id}/comment")
def add_incident_comment(
    incident_id: str,
    body: IncidentCommentRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_incident_access(incident_id, current_user)
    updated = incident_service_v2.add_comment(incident_id, current_user.username, body.comment.strip())
    if not updated:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    incident_service_v2.log_audit(
        current_user,
        "COMMENT_INCIDENT",
        updated,
        {"comment_length": len(body.comment.strip())},
    )
    return updated.model_dump(mode="json")


@router.post("/{incident_id}/work-note")
def add_incident_work_note(
    incident_id: str,
    body: IncidentWorkNoteRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_incident_access(incident_id, current_user)
    updated = incident_service_v2.add_work_note(incident_id, current_user.username, body.note.strip())
    if not updated:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    incident_service_v2.log_audit(
        current_user,
        "WORK_NOTE_INCIDENT",
        updated,
        {"note_length": len(body.note.strip())},
    )
    return updated.model_dump(mode="json")
