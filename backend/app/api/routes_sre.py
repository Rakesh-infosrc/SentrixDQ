from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.domain.sre_models import SREMetricsRollup
from app.services.sre_metrics_service import sre_metrics_service
from app.services.rbac_scope_service import RbacScopeService

router = APIRouter(prefix="/sre", tags=["sre-metrics"])


@router.get("/metrics", response_model=SREMetricsRollup)
async def get_sre_metrics(
    scope: str = Query("global", pattern="^(global|connection|team|app)$"),
    scope_id: Optional[str] = Query(None),
    window: str = Query("7d", pattern="^(24h|7d|30d)$"),
    connection_ids: Optional[list[str]] = Query(None),
    force: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    # Scope connections by RBAC
    requested_ids = [cid.strip() for cid in connection_ids or [] for cid in str(cid).split(",") if cid.strip()]
    if not RbacScopeService.is_super_admin(current_user):
        allowed = RbacScopeService.get_allowed_connections(current_user)
        if allowed is not None:
            if requested_ids:
                requested_ids = [cid for cid in allowed if cid in set(requested_ids)]
            else:
                requested_ids = list(allowed)

    return sre_metrics_service.get_rollup(
        scope=scope,
        scope_id=scope_id,
        window=window,
        connection_ids=requested_ids or None,
        force_recompute=force,
    )

