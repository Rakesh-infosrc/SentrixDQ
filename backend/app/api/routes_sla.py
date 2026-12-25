import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel

from app.domain.auth_models import User, UserRole
from app.domain.sla_models import SLAConfig, SLABreach, SLAMetrics, SLATarget
from app.services.gcp.firestore_sla_store import sla_store
from app.core.dependencies import get_current_user, require_admin, require_super_admin
from app.services.audit_service import audit_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sla", tags=["sla"])

class SLAConfigCreate(BaseModel):
    name: str
    description: Optional[str] = None
    app_id: str
    targets: List[SLATarget]
    notification_channels: List[str] = ["EMAIL"]

@router.get("/configs", response_model=List[SLAConfig])
async def list_sla_configs(current_user: User = Depends(get_current_user)):
    return sla_store.list_configs()

@router.post("/configs", response_model=SLAConfig)
async def create_sla_config(
    body: SLAConfigCreate,
    current_user: User = Depends(require_admin)
):
    sla_id = f"sla_{uuid.uuid4().hex[:8]}"
    config = SLAConfig(
        sla_id=sla_id,
        name=body.name,
        description=body.description,
        app_id=body.app_id,
        targets=body.targets,
        notification_channels=body.notification_channels,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    created = sla_store.create_config(config)
    
    audit_service.log_config_change(
        user=current_user,
        action="CREATE_SLA_CONFIG",
        resource_type="SLA_CONFIG",
        resource_id=sla_id,
        details={"app_id": body.app_id}
    )
    
    return created

@router.get("/metrics/{app_id}", response_model=Optional[SLAMetrics])
async def get_app_sla_metrics(app_id: str, current_user: User = Depends(get_current_user)):
    return sla_store.get_metrics(app_id)

@router.get("/breaches", response_model=List[SLABreach])
async def list_sla_breaches(
    app_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user)
):
    return sla_store.list_breaches(app_id=app_id)
