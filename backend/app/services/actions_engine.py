"""
Enterprise Actions, Alerting & Pipeline Gate Engine (DQX + Observability-inspired).

Provides:
- Safe condition evaluation over DQ run metrics (dq_score, failed_rules, error_rules, etc.)
- Alert cooldown & status-change suppression state store (prevents streaming alert floods)
- Multi-destination delivery: Microsoft Teams, PagerDuty Events API v2, Slack, Webhook (Basic-auth / SNS bridge)
- Deferred FailPipeline circuit breaker (for AWS Step Functions & post-EMR quality gates)
"""
from __future__ import annotations

import ast
import base64
import json
import logging
import operator
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

_SAFE_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class DQActionConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action_id: str = Field(default_factory=lambda: f"act-{uuid4().hex[:8]}")
    name: str
    action_type: Literal["teams", "pagerduty", "slack", "webhook", "fail_pipeline"]
    enabled: bool = True
    connection_id: str | None = None
    datasource: str | None = None
    table_name: str | None = None  # None or "*" = applies to all tables
    condition: str = "failed_rules > 0"
    cooldown_minutes: int = Field(default=15, ge=0, le=10080)
    on_status_change_only: bool = False
    target_url: str | None = None
    routing_key: str | None = None  # PagerDuty Events v2 routing_key
    username: str | None = None
    password: str | None = None
    message_prefix: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ActionEventRecord(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt-{uuid4().hex[:10]}")
    action_id: str
    action_name: str
    action_type: str
    table_name: str
    datasource: str
    fired: bool
    status: Literal["FIRED", "SUPPRESSED", "CONDITION_FALSE", "FAILED"]
    reason: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def _state_dir() -> Path:
    d = Path(__file__).resolve().parents[2] / "local_data" / "actions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _actions_file() -> Path:
    return _state_dir() / "actions.json"


def _suppressions_file() -> Path:
    return _state_dir() / "suppression_state.json"


def _events_file() -> Path:
    return _state_dir() / "action_events.json"


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def list_actions(*, table_name: str | None = None) -> list[DQActionConfig]:
    from app.core.request_context import get_active_lakebase_branch

    active_branch = get_active_lakebase_branch()
    if active_branch != "production":
        try:
            from app.providers.databricks import lakebase

            if lakebase.is_lakebase_configured():
                lb_items = lakebase.list_branch_action_policies(branch=active_branch, table_name=table_name)
                if lb_items:
                    return [DQActionConfig(**x) for x in lb_items]
        except Exception:
            pass

    raw = _load_json(_actions_file(), [])
    items = [DQActionConfig(**x) for x in raw if isinstance(x, dict)]
    if table_name:
        items = [a for a in items if not a.table_name or a.table_name in ("*", table_name)]
    return items


def save_action(action: DQActionConfig) -> DQActionConfig:
    from app.core.request_context import get_active_lakebase_branch

    active_branch = get_active_lakebase_branch()
    payload = action.model_dump(mode="json")

    if active_branch != "production":
        try:
            from app.providers.databricks import lakebase

            if lakebase.is_lakebase_configured():
                lakebase.upsert_branch_action_policy(payload, branch=active_branch)
                return action
        except Exception:
            pass

    items = [a.model_dump(mode="json") for a in list_actions() if a.action_id != action.action_id]
    items.append(payload)
    _save_json(_actions_file(), items)
    try:
        from app.providers.databricks import lakebase

        if lakebase.is_lakebase_configured():
            lakebase.upsert_branch_action_policy(payload, branch="production")
    except Exception:
        pass
    return action


def delete_action(action_id: str) -> bool:
    from app.core.request_context import get_active_lakebase_branch

    active_branch = get_active_lakebase_branch()
    if active_branch != "production":
        try:
            from app.providers.databricks import lakebase

            if lakebase.is_lakebase_configured():
                return lakebase.delete_branch_action_policy(action_id, branch=active_branch)
        except Exception:
            pass

    existing = list_actions()
    remaining = [a.model_dump(mode="json") for a in existing if a.action_id != action_id]
    if len(remaining) == len(existing):
        return False
    _save_json(_actions_file(), remaining)
    try:
        from app.providers.databricks import lakebase

        if lakebase.is_lakebase_configured():
            lakebase.delete_branch_action_policy(action_id, branch="production")
    except Exception:
        pass
    return True


def list_action_events(limit: int = 50) -> list[dict[str, Any]]:
    raw = _load_json(_events_file(), [])
    return list(reversed(raw[-limit:]))


def _record_event(evt: ActionEventRecord) -> None:
    events = _load_json(_events_file(), [])
    events.append(evt.model_dump(mode="json"))
    _save_json(_events_file(), events[-200:])


def evaluate_condition(expr: str, metrics: dict[str, Any]) -> bool:
    """
    Safely evaluate simple boolean expressions against run metrics without eval().
    Supports: ==, !=, <, <=, >, >=, and, or, not, arithmetic, parentheses.
    """
    cleaned = (expr or "").strip()
    if not cleaned:
        return True
    tree = ast.parse(cleaned, mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in metrics:
                return metrics[node.id]
            raise ValueError(f"Unknown metric variable: {node.id}")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not bool(_eval(node.operand))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -float(_eval(node.operand))
        if isinstance(node, ast.BoolOp):
            vals = [_eval(v) for v in node.values]
            return all(vals) if isinstance(node.op, ast.And) else any(vals)
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](float(_eval(node.left)), float(_eval(node.right)))
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = _eval(comp)
                if type(op) not in _SAFE_OPS or not _SAFE_OPS[type(op)](left, right):
                    return False
                left = right
            return True
        raise ValueError(f"Unsupported condition node: {type(node).__name__}")

    return bool(_eval(tree))


def _check_suppression(action: DQActionConfig, table_name: str, condition_met: bool) -> tuple[bool, str]:
    key = f"{action.action_id}::{table_name}"
    state_map = _load_json(_suppressions_file(), {})
    prev = state_map.get(key) or {}
    now = datetime.now(timezone.utc)

    if action.on_status_change_only and prev.get("last_condition") == condition_met:
        return False, "Suppressed (status unchanged since last run)."

    if not condition_met:
        state_map[key] = {"last_condition": False, "last_fired_ts": prev.get("last_fired_ts")}
        _save_json(_suppressions_file(), state_map)
        return False, "Condition evaluated to False."

    last_ts_str = prev.get("last_fired_ts")
    if last_ts_str and action.cooldown_minutes > 0:
        try:
            last_ts = datetime.fromisoformat(last_ts_str)
            elapsed_min = (now - last_ts).total_seconds() / 60.0
            if elapsed_min < action.cooldown_minutes:
                return False, f"Suppressed by cooldown ({elapsed_min:.1f}m < {action.cooldown_minutes}m)."
        except Exception:
            pass

    state_map[key] = {"last_condition": True, "last_fired_ts": now.isoformat()}
    _save_json(_suppressions_file(), state_map)
    return True, "Triggered"


def _dispatch_http_action(
    action: DQActionConfig,
    *,
    table_name: str,
    datasource: str,
    metrics: dict[str, Any],
    summary: str,
) -> tuple[bool, str]:
    url = (action.target_url or "").strip()
    title = f"[DQ Alert] {action.name}: {table_name}"
    if action.message_prefix:
        summary = f"{action.message_prefix} — {summary}"

    if action.action_type == "teams":
        if not url:
            return False, "Teams webhook URL is required."
        payload = {
            "@type": "MessageCard",
            "@context": "http://schema.org/extensions",
            "summary": summary,
            "sections": [
                {
                    "activityTitle": title,
                    "facts": [{"name": str(k), "value": str(v)} for k, v in metrics.items()],
                }
            ],
        }
    elif action.action_type == "slack":
        if not url:
            return False, "Slack webhook URL is required."
        facts = "\n".join(f"• *{k}*: `{v}`" for k, v in metrics.items())
        payload = {"text": f"*{title}*\n{summary}\n{facts}"}
    elif action.action_type == "pagerduty":
        url = url or "https://events.pagerduty.com/v2/enqueue"
        if not (action.routing_key or "").strip():
            return False, "PagerDuty routing_key is required."
        payload = {
            "routing_key": action.routing_key,
            "event_action": "trigger",
            "dedup_key": f"dq-{datasource}-{table_name}",
            "payload": {
                "summary": f"{title}: {summary}",
                "source": f"{datasource}:{table_name}",
                "severity": "critical" if int(metrics.get("error_rules", 0)) > 0 else "warning",
                "custom_details": metrics,
            },
        }
    else:
        # Generic webhook / AWS SNS bridge
        if not url:
            return False, "Webhook URL is required."
        payload = {
            "title": title,
            "summary": summary,
            "datasource": datasource,
            "table_name": table_name,
            "metrics": metrics,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    headers = {"Content-Type": "application/json"}
    if action.username and action.password:
        token = base64.b64encode(f"{action.username}:{action.password}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload, headers=headers)
        if 200 <= resp.status_code < 300:
            return True, f"Delivered HTTP {resp.status_code}"
        return False, f"Destination returned HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as e:
        return False, f"HTTP delivery error: {e}"


class PipelineGateFailedError(RuntimeError):
    """Raised by FailPipeline action after all alert notifications are sent."""


def evaluate_post_run_actions(
    *,
    datasource: str,
    table_name: str,
    metrics: dict[str, Any],
    raise_on_fail_pipeline: bool = False,
) -> dict[str, Any]:
    """
    Evaluate all enabled actions matching `table_name`.
    Always dispatches alert actions BEFORE evaluating `fail_pipeline` (DQX terminal deferral).
    """
    actions = [a for a in list_actions(table_name=table_name) if a.enabled]
    summary = (
        f"DQ Score={metrics.get('dq_score', 0)}% | "
        f"Failed={metrics.get('failed_rules', 0)}/{metrics.get('total_rules', 0)} | "
        f"Unexpected Rows={metrics.get('unexpected_rows', 0)}"
    )

    alert_actions = [a for a in actions if a.action_type != "fail_pipeline"]
    gate_actions = [a for a in actions if a.action_type == "fail_pipeline"]

    fired_events: list[dict[str, Any]] = []
    suppressed_events: list[dict[str, Any]] = []
    gate_failures: list[str] = []

    for act in alert_actions + gate_actions:
        try:
            cond_ok = evaluate_condition(act.condition, metrics)
        except Exception as e:
            evt = ActionEventRecord(
                action_id=act.action_id,
                action_name=act.name,
                action_type=act.action_type,
                table_name=table_name,
                datasource=datasource,
                fired=False,
                status="FAILED",
                reason=f"Invalid condition '{act.condition}': {e}",
                metrics=metrics,
            )
            _record_event(evt)
            suppressed_events.append(evt.model_dump(mode="json"))
            continue

        should_fire, reason = _check_suppression(act, table_name, cond_ok)
        if not should_fire:
            status_val: Literal["CONDITION_FALSE", "SUPPRESSED"] = "CONDITION_FALSE" if not cond_ok else "SUPPRESSED"
            evt = ActionEventRecord(
                action_id=act.action_id,
                action_name=act.name,
                action_type=act.action_type,
                table_name=table_name,
                datasource=datasource,
                fired=False,
                status=status_val,
                reason=reason,
                metrics=metrics,
            )
            _record_event(evt)
            suppressed_events.append(evt.model_dump(mode="json"))
            continue

        if act.action_type == "fail_pipeline":
            msg = f"Pipeline gate '{act.name}' failed: {summary} (condition: {act.condition})"
            gate_failures.append(msg)
            evt = ActionEventRecord(
                action_id=act.action_id,
                action_name=act.name,
                action_type=act.action_type,
                table_name=table_name,
                datasource=datasource,
                fired=True,
                status="FIRED",
                reason=msg,
                metrics=metrics,
            )
            _record_event(evt)
            fired_events.append(evt.model_dump(mode="json"))
        else:
            ok, deliv_msg = _dispatch_http_action(
                act, table_name=table_name, datasource=datasource, metrics=metrics, summary=summary
            )
            evt = ActionEventRecord(
                action_id=act.action_id,
                action_name=act.name,
                action_type=act.action_type,
                table_name=table_name,
                datasource=datasource,
                fired=ok,
                status="FIRED" if ok else "FAILED",
                reason=deliv_msg,
                metrics=metrics,
            )
            _record_event(evt)
            fired_events.append(evt.model_dump(mode="json"))

    if gate_failures and raise_on_fail_pipeline:
        raise PipelineGateFailedError("; ".join(gate_failures))

    return {
        "evaluated": len(alert_actions) + len(gate_actions),
        "fired": fired_events,
        "suppressed_or_skipped": suppressed_events,
        "gate_passed": len(gate_failures) == 0,
        "gate_failures": gate_failures,
    }
