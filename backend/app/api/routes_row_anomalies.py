"""API routes for Grouped & Time-Trend Row Anomaly Detection."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.services.rbac_scope_service import RbacScopeService
from app.services.row_anomaly_service import detect_table_row_anomalies

router = APIRouter(tags=["row-anomalies"])


class RowAnomalyDetectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    connection_id: str | None = None
    columns: list[str] | None = None
    exclude_columns: list[str] | None = None
    baseline_by: list[str] | None = None
    baseline_over_time: str | None = None
    threshold_pct: float = 95.0
    sample_limit: int = 5000


@router.post("/tables/{datasource}/{table_name}/anomalies/detect")
def run_row_anomaly_detection(
    datasource: str,
    table_name: str,
    body: RowAnomalyDetectRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Detect grouped and temporal multivariate anomalies on a table sample."""
    RbacScopeService.require_table_access(current_user, datasource, table_name, body.connection_id)
    try:
        return detect_table_row_anomalies(
            datasource=datasource,
            table_name=table_name,
            connection_id=body.connection_id,
            columns=body.columns,
            exclude_columns=body.exclude_columns,
            baseline_by=body.baseline_by,
            baseline_over_time=body.baseline_over_time,
            threshold_pct=body.threshold_pct,
            sample_limit=body.sample_limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Anomaly detection failed: {e}")
