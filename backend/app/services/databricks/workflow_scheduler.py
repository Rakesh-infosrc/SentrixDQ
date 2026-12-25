"""Databricks Workflow scheduler — production replacement for in-process APScheduler."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings
from app.platform.scheduler_publish import publish_table_run_event
from app.services.platform.native_mode import use_workflow_scheduler
from app.services.platform.store_factory import get_schedule_store

logger = logging.getLogger(__name__)


def register_schedule_for_workflow(datasource: str, table_name: str, config: dict[str, Any]) -> None:
    """Persist schedule in Delta (via schedule_store) — execution is driven by Workflow tick."""
    if not use_workflow_scheduler():
        return
    logger.info(
        "[workflow-scheduler] registered schedule datasource=%s table=%s enabled=%s",
        datasource,
        table_name,
        config.get("enabled", True),
    )
    _maybe_trigger_workflow_job()


def _maybe_trigger_workflow_job() -> None:
    from app.core.databricks_config import get_databricks_settings

    settings = get_databricks_settings()
    job_id = settings.workflow_job_id
    if not job_id:
        return
    try:
        from app.providers.databricks.workflow_adapter import DatabricksWorkflowProvider

        DatabricksWorkflowProvider().run_job_now(int(job_id), {"mode": "orchestrator"})
    except Exception as exc:
        logger.debug("[workflow-scheduler] workflow job trigger skipped: %s", exc)


def evaluate_due_schedules(*, limit: int = 50) -> list[dict[str, Any]]:
    """Return schedule records that are due for execution now."""
    now = datetime.now(timezone.utc)
    due: list[dict[str, Any]] = []
    for rec in get_schedule_store().list_schedules(enabled_only=True):
        if not _is_due(rec, now):
            continue
        due.append(rec)
        if len(due) >= limit:
            break
    return due


def _is_due(rec: dict[str, Any], now: datetime) -> bool:
    """Due check for daily HH:MM schedules (workflow runs every minute)."""
    freq = str(rec.get("frequency") or "daily").lower()
    if freq == "cron":
        return False
    time_str = str(rec.get("time") or "00:00")
    try:
        hour, minute = [int(x) for x in time_str.split(":", 1)]
    except Exception:
        hour, minute = 0, 0
    return now.hour == hour and now.minute == minute


def publish_due_table_runs() -> list[str]:
    """Enqueue due table runs into scheduler.queue for the Workflow consumer."""
    settings = get_settings()
    env = settings.environment.value
    message_ids: list[str] = []
    for rec in evaluate_due_schedules():
        datasource = str(rec.get("datasource") or "")
        table_name = str(rec.get("table_name") or "")
        if not datasource or not table_name:
            continue
        payload = {
            "env": env,
            "datasource": datasource,
            "table_name": table_name,
            "run_mode": "full",
            "requested_by": "databricks-workflow",
            "connection_id": rec.get("connection_id"),
        }
        msg_id = publish_table_run_event(payload)
        if msg_id:
            message_ids.append(msg_id)
            logger.info(
                "[workflow-scheduler] queued table run datasource=%s table=%s message_id=%s",
                datasource,
                table_name,
                msg_id,
            )
    return message_ids


def process_queue_batch(*, max_messages: int = 10) -> int:
    """Pull READY messages from scheduler.queue and trigger table runs via HTTP."""
    from app.core.container import get_platform_container
    import json

    queue = get_platform_container().queue
    messages = queue.pull("scheduler", max_messages=max_messages, timeout_sec=1.0)
    processed = 0
    for message in messages:
        try:
            payload = json.loads(message.body.decode("utf-8")) if message.body else {}
        except Exception:
            payload = {}
        if _trigger_table_run_http(payload):
            message.ack()
            processed += 1
        else:
            message.nack()
    return processed


def _trigger_table_run_http(payload: dict[str, Any]) -> bool:
    settings = get_settings()
    token = settings.scheduler_secret_token
    if not token:
        logger.warning("[workflow-scheduler] SCHEDULER_SECRET_TOKEN not configured")
        return False
    host = "127.0.0.1" if settings.host == "0.0.0.0" else settings.host
    port = settings.listen_port
    import requests

    try:
        resp = requests.post(
            f"http://{host}:{port}/api/scheduler/trigger/table",
            headers={"X-Scheduler-Token": token, "Content-Type": "application/json"},
            json=payload,
            timeout=settings.scheduler_health_check_timeout,
        )
        return resp.status_code < 300
    except Exception as exc:
        logger.warning("[workflow-scheduler] trigger HTTP failed: %s", exc)
        return False
