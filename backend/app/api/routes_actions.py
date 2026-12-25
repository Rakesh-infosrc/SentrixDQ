"""
API endpoints for DQX-inspired Quarantine/Split, EMR PySpark Export,
Alerting Actions (Teams/PagerDuty/Slack/Webhook), and Pipeline Gates.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from app.core.dependencies import get_current_user
from app.domain.auth_models import User
from app.domain.schemas import ExecutionRequest, RunMode
from app.services.actions_engine import (
    DQActionConfig,
    delete_action,
    evaluate_post_run_actions,
    list_action_events,
    list_actions,
    save_action,
)
from app.services.quarantine_service import generate_emr_pyspark_script, run_quarantine_split

router = APIRouter(tags=["dq-extended"])


class QuarantineRunRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    connection_id: str | None = None
    sample_limit: int = 50
    materialize_table: str | None = None


@router.post("/tables/{datasource}/{table_name}/quarantine/run")
def run_table_quarantine(
    datasource: str,
    table_name: str,
    body: QuarantineRunRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Run row-level split evaluation (valid vs. quarantined rows) and optionally write a DLQ table."""
    try:
        return run_quarantine_split(
            datasource=datasource,
            table_name=table_name,
            connection_id=body.connection_id,
            sample_limit=body.sample_limit,
            materialize_table=body.materialize_table,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Quarantine evaluation failed: {e}")


@router.get("/tables/{datasource}/{table_name}/export/pyspark")
def export_table_pyspark(
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(default=None),
    quarantine_table: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Export configured DQ + split/quarantine logic as an AWS EMR Serverless PySpark pipeline."""
    return generate_emr_pyspark_script(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        quarantine_table=quarantine_table,
    )


@router.get("/actions")
def get_actions(
    table_name: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return {"items": [a.model_dump(mode="json") for a in list_actions(table_name=table_name)]}


@router.post("/actions")
def upsert_action(
    payload: DQActionConfig,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    saved = save_action(payload)
    return saved.model_dump(mode="json")


@router.delete("/actions/{action_id}")
def remove_action(
    action_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not delete_action(action_id):
        raise HTTPException(status_code=404, detail="Action not found.")
    return {"status": "deleted", "action_id": action_id}


@router.post("/actions/{action_id}/test")
def test_action_delivery(
    action_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.actions_engine import _dispatch_http_action

    target = next((a for a in list_actions() if a.action_id == action_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Action not found.")
    metrics = {"dq_score": 82.5, "failed_rules": 1, "error_rules": 1, "total_rules": 4, "unexpected_rows": 42}
    if target.action_type == "fail_pipeline":
        return {"status": "ok", "message": f"FailPipeline gate rule '{target.condition}' ready."}
    ok, msg = _dispatch_http_action(
        target,
        table_name=target.table_name or "demo.test_table",
        datasource=target.datasource or "databricks",
        metrics=metrics,
        summary="Test alert from DQ Observability",
    )
    return {"status": "ok" if ok else "failed", "message": msg}


@router.get("/actions/events")
def get_action_events(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return {"items": list_action_events(limit=limit)}


@router.post("/actions/gate/{datasource}/{table_name}")
def run_pipeline_quality_gate(
    datasource: str,
    table_name: str,
    connection_id: str | None = Query(default=None),
    fail_on_error: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    AWS Step Functions / CI/CD Quality Gate: executes table rules, evaluates alerting actions,
    and returns gate_passed=True/False (or HTTP 409 if fail_on_error=True and gate fails).
    """
    from app.services.dq_runner import run_table_checks

    req = ExecutionRequest(
        datasource=datasource,  # type: ignore[arg-type]
        table_name=table_name,
        connection_id=connection_id,
        run_mode=RunMode.full,
        run_as=current_user.username or "pipeline_gate",
    )
    res = run_table_checks(req)
    failed_cnt = sum(1 for r in res.rule_results if str(r.status) in ("FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR"))
    unexp_rows = sum((r.unexpected_count or 0) for r in res.rule_results)
    metrics = {
        "dq_score": round(float(res.table_score or res.dq_score or 0.0), 2),
        "failed_rules": failed_cnt,
        "error_rules": sum(1 for r in res.rule_results if str(r.status) in ("ERROR", "RuleStatus.ERROR")),
        "total_rules": len(res.rule_results),
        "unexpected_rows": unexp_rows,
    }
    action_report = evaluate_post_run_actions(
        datasource=datasource,
        table_name=table_name,
        metrics=metrics,
        raise_on_fail_pipeline=False,
    )
    gate_passed = bool(action_report["gate_passed"]) and (not fail_on_error or failed_cnt == 0)
    payload = {
        "gate_passed": gate_passed,
        "execution_id": str(res.execution_id),
        "metrics": metrics,
        "actions": action_report,
    }
    if not gate_passed and fail_on_error:
        raise HTTPException(status_code=409, detail=payload)
    return payload
