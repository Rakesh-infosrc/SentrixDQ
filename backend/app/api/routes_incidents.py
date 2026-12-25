from __future__ import annotations
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.domain.incident_models import Incident, IncidentCreate, IncidentUpdate, IncidentStatus
from app.services.incident_service import incident_service

router = APIRouter(prefix="/incidents", tags=["incidents"])

@router.post("/", response_model=Incident, status_code=status.HTTP_201_CREATED)
async def create_incident(
    request: IncidentCreate,
    current_user: User = Depends(get_current_user)
):
    """Raise a new data quality incident ticket."""
    try:
        return incident_service.create_incident(request, current_user.username)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create incident: {str(e)}"
        )

@router.get("/", response_model=List[Incident])
async def list_incidents(
    datasource: Optional[str] = Query(None),
    table_name: Optional[str] = Query(None),
    status: Optional[IncidentStatus] = Query(None),
    current_user: User = Depends(get_current_user)
):
    """List and filter data quality incidents."""
    return incident_service.list_incidents(
        datasource=datasource,
        table_name=table_name,
        status=status
    )

@router.get("/{incident_id}", response_model=Incident)
async def get_incident(
    incident_id: str,
    current_user: User = Depends(get_current_user)
):
    """Fetch details for a specific incident."""
    incident = incident_service.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident

@router.patch("/{incident_id}", response_model=Incident)
async def update_incident(
    incident_id: str,
    request: IncidentUpdate,
    current_user: User = Depends(get_current_user)
):
    """Update incident status, assignee, or fix explanation."""
    incident = incident_service.get_incident(incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
        
    try:
        return incident_service.update_incident(incident_id, request)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update incident: {str(e)}"
        )

@router.delete("/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident(
    incident_id: str,
    current_user: User = Depends(get_current_user)
):
    """Remove an incident ticket (Admin only)."""
    # Simple check for role (can be refined with RBAC service)
    if current_user.role.upper() != "SUPER_ADMIN":
         raise HTTPException(status_code=403, detail="Only Super Admins can delete incidents.")
         
    from app.services.results_store import get_engine, dq_incidents
    from sqlalchemy import delete
    
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(delete(dq_incidents).where(dq_incidents.c.incident_id == incident_id))
    return None
