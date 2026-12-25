from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from pydantic import BaseModel, ConfigDict

from app.services.anomaly_detector import (
    recompute_anomalies_for_table,
)
from app.core.config import get_settings
from app.services.platform.store_factory import get_anomaly_store
from app.core.dependencies import get_current_user, get_current_user_optional
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService



router = APIRouter(prefix="/anomalies", tags=["anomalies"])


class StatusPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "ack", "closed"]

def _encode_id(pk: str, sk: str) -> str:
    raw = json.dumps({"pk": pk, "sk": sk}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8").rstrip("=")


def _decode_id(anomaly_id: str) -> tuple[str, str]:
    s = anomaly_id.strip()
    pad = "=" * (-len(s) % 4)
    try:
        raw = base64.urlsafe_b64decode((s + pad).encode("utf-8")).decode("utf-8")
        obj = json.loads(raw)
        pk = obj.get("pk")
        sk = obj.get("sk")
        if isinstance(pk, str) and isinstance(sk, str):
            return pk, sk
    except Exception:
        pass
    raise ValueError("Invalid anomaly id.")


@router.get("", response_model=None)
def get_anomalies(
    request: Request,
    datasource: str | None = Query(None),
    table_name: str | None = Query(None),
    days: int = Query(7, ge=1, le=365),
    current_user: User | None = Depends(get_current_user_optional),
) -> dict[str, Any] | FileResponse:
    # Browser navigation to /anomalies should render the SPA page, not hit API auth.
    accept = request.headers.get("accept", "")
    if datasource is None and table_name is None and "text/html" in accept:
        frontend_index = Path("/app/frontend/dist/index.html")
        if frontend_index.exists():
            return FileResponse(frontend_index)

    if current_user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    if datasource is None or table_name is None:
        raise HTTPException(status_code=422, detail="datasource and table_name are required")

    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource, None, None, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource} table '{table_name}' is not allowed for your account."
            )

    env = get_settings().environment.value

    items = get_anomaly_store().list_anomalies(env, datasource, table_name, days=days)
    # Provide a stable opaque id for patching status
    for it in items:
        pk = it.get("pk")
        sk = it.get("sk")
        if isinstance(pk, str) and isinstance(sk, str):
            it["id"] = _encode_id(pk, sk)
    return {
        "datasource": datasource,
        "table_name": table_name,
        "days": days,
        "items": items,
    }


@router.post("/recompute")
def recompute_anomalies(
    datasource: str = Query(...),
    table_name: str = Query(...),
    days: int = Query(7, ge=1, le=365),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(
            current_user, datasource, None, None, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource} table '{table_name}' is not allowed for your account."
            )
    try:

        inserted = recompute_anomalies_for_table(datasource, table_name, days=days)
        return {"status": "success", "inserted": inserted, "datasource": datasource, "table_name": table_name, "days": days}
    except RuntimeError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to recompute anomalies: {str(e)}")


@router.patch("/{anomaly_id}/status")
def patch_anomaly_status(
    anomaly_id: str, 
    body: StatusPatch,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    try:
        pk, sk = _decode_id(anomaly_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not RbacScopeService.is_super_admin(current_user):
        pk_parts = pk.split("#")
        if len(pk_parts) >= 3:
            ds = pk_parts[1]
            tn = pk_parts[2]
            if not RbacScopeService.table_allowed(current_user, ds, None, None, tn):
                raise HTTPException(status_code=403, detail="Not allowed to update status for this anomaly.")


    try:
        updated = get_anomaly_store().update_anomaly_status(pk, sk, body.status)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update anomaly status: {e}")

    return {"status": "success", "id": anomaly_id, "new_status": updated.get("status")}

