"""
API endpoints for DQX-inspired Quarantine/Split, EMR PySpark Export,
Alerting Actions (Teams/PagerDuty/Slack/Webhook), and Pipeline Gates.
"""
from __future__ import annotations

from typing import Any

from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from app.core.dependencies import get_current_user, require_admin
from app.domain.auth_models import User, UserRole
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
from app.services.rbac_scope_service import RbacScopeService

router = APIRouter(tags=["dq-extended"])

_MASK = "********"


def _mask_url(url: str | None) -> str | None:
    if not url:
        return url
    try:
        parts = urlsplit(url)
        if not parts.scheme or not parts.netloc:
            return _MASK
        masked_path = parts.path
        if len(masked_path) > 12:
            masked_path = masked_path[:6] + "/***"
        return urlunsplit((parts.scheme, parts.netloc, masked_path, "", ""))
    except Exception:
        return _MASK


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) <= 4:
        return _MASK
    return "****" + value[-4:]


def _mask_action(action: DQActionConfig) -> dict[str, Any]:
    data = action.model_dump(mode="json")
    has_pw = bool(data.get("password"))
    has_rk = bool(data.get("routing_key"))
    has_url = bool(data.get("target_url"))
    if has_pw:
        data["password"] = _MASK
    if has_rk:
        data["routing_key"] = _mask_secret(data.get("routing_key"))
    if has_url:
        data["target_url"] = _mask_url(data.get("target_url"))
    data["has_password"] = has_pw
    data["has_routing_key"] = has_rk
    return data


def _require_action_permission(user: User, table_name: str | None, datasource: str | None, connection_id: str | None) -> None:
    if RbacScopeService.is_super_admin(user):
        return
    is_global = not table_name or table_name.strip() == "*"
    if is_global:
        if user.role not in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
            raise HTTPException(
                status_code=403,
                detail="Admin access required to manage organization-wide alert policies.",
            )
        return
    if user.role == UserRole.USER and not RbacScopeService.table_allowed(
        user, datasource or "databricks", connection_id, None, table_name
    ):
        raise HTTPException(status_code=403, detail=f"Access denied for table '{table_name}'.")
    RbacScopeService.require_table_access(user, datasource or "databricks", table_name, connection_id)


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
    RbacScopeService.require_table_access(current_user, datasource, table_name, body.connection_id)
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
    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)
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
    actions = list_actions(table_name=table_name)
    if not RbacScopeService.is_super_admin(current_user):
        actions = [
            a
            for a in actions
            if (not a.table_name or a.table_name == "*")
            or RbacScopeService.table_allowed(
                current_user, a.datasource or "databricks", a.connection_id, None, a.table_name
            )
        ]
    return {"items": [_mask_action(a) for a in actions]}


@router.post("/actions")
def upsert_action(
    payload: DQActionConfig,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.audit_service import audit_service

    _require_action_permission(current_user, payload.table_name, payload.datasource, payload.connection_id)
    existing = next((a for a in list_actions() if a.action_id == payload.action_id), None)
    if existing:
        if payload.password == _MASK:
            payload.password = existing.password
        if payload.routing_key and payload.routing_key.startswith("****"):
            payload.routing_key = existing.routing_key
        if payload.target_url and "/***" in payload.target_url:
            payload.target_url = existing.target_url

    saved = save_action(payload)
    audit_service.log_activity(
        user=current_user,
        action="SAVE_ALERT_POLICY",
        resource_type="ALERT_POLICY",
        resource_id=saved.action_id,
        details={"name": saved.name, "type": saved.action_type, "condition": saved.condition, "table": saved.table_name or "*"},
    )
    return _mask_action(saved)


@router.delete("/actions/{action_id}")
def remove_action(
    action_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.audit_service import audit_service

    target = next((a for a in list_actions() if a.action_id == action_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Action not found.")
    _require_action_permission(current_user, target.table_name, target.datasource, target.connection_id)

    if not delete_action(action_id):
        raise HTTPException(status_code=404, detail="Action not found.")
    audit_service.log_activity(
        user=current_user,
        action="DELETE_ALERT_POLICY",
        resource_type="ALERT_POLICY",
        resource_id=action_id,
        details={"action_id": action_id},
    )
    return {"status": "deleted", "action_id": action_id}


@router.post("/actions/{action_id}/test")
def test_action_delivery(
    action_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.actions_engine import _dispatch_http_action
    from app.services.audit_service import audit_service

    target = next((a for a in list_actions() if a.action_id == action_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Action not found.")
    _require_action_permission(current_user, target.table_name, target.datasource, target.connection_id)
    metrics = {"dq_score": 82.5, "failed_rules": 1, "error_rules": 1, "total_rules": 4, "unexpected_rows": 42}
    if target.action_type == "fail_pipeline":
        audit_service.log_activity(
            user=current_user,
            action="TEST_ALERT_POLICY",
            resource_type="ALERT_POLICY",
            resource_id=action_id,
            details={"status": "ok", "type": "fail_pipeline"},
        )
        return {"status": "ok", "message": f"FailPipeline gate rule '{target.condition}' ready."}
    ok, msg = _dispatch_http_action(
        target,
        table_name=target.table_name or "demo.test_table",
        datasource=target.datasource or "databricks",
        metrics=metrics,
        summary="Test alert from DQ Observability",
    )
    audit_service.log_activity(
        user=current_user,
        action="TEST_ALERT_POLICY",
        resource_type="ALERT_POLICY",
        resource_id=action_id,
        details={"status": "ok" if ok else "failed"},
    )
    return {"status": "ok" if ok else "failed", "message": msg}


@router.get("/actions/events")
def get_action_events(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    items = list_action_events(limit=limit)
    if not RbacScopeService.is_super_admin(current_user):
        items = [
            ev
            for ev in items
            if (ev.get("table_name") in (None, "", "*"))
            or RbacScopeService.table_allowed(
                current_user, str(ev.get("datasource") or "databricks"), None, None, str(ev.get("table_name") or "")
            )
        ]
    return {"items": items}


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

    RbacScopeService.require_table_access(current_user, datasource, table_name, connection_id)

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
