from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.core.dependencies import get_current_user, require_admin
from app.domain.auth_models import User
from app.domain.slo_models import SLOConfig, SLOStatus
from app.services.slo_service import slo_service
from app.services.gcp.firestore_slo_store import slo_store

router = APIRouter(prefix="/slo", tags=["slo"])


class SLOConfigCreate(BaseModel):
    name: str
    description: Optional[str] = None
    app_id: str
    target_pct: float = 99.5
    window: str = "30d"


@router.get("/configs", response_model=list[SLOConfig])
async def list_slo_configs(current_user: User = Depends(get_current_user)):
    return slo_store.list_configs()


@router.post("/configs", response_model=SLOConfig)
async def create_slo_config(body: SLOConfigCreate, current_user: User = Depends(require_admin)):
    slo_id = f"slo_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    cfg = SLOConfig(
        slo_id=slo_id,
        name=body.name,
        description=body.description,
        app_id=body.app_id,
        target_pct=float(body.target_pct),
        window=body.window,
        created_at=now,
        updated_at=now,
    )
    return slo_store.upsert_config(cfg)


@router.get("/status/{app_id}", response_model=SLOStatus)
async def get_slo_status(
    app_id: str,
    window: str = Query("30d", pattern="^(7d|30d|90d)$"),
    force: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    return slo_service.get_status(app_id=app_id, window=window, force=force)

