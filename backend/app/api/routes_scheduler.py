import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Depends, Header, Request
from pydantic import BaseModel

from app.core.config import get_settings
from app.domain.models import DatasourceType
from app.domain.schemas import RunMode
from app.services.platform.store_factory import get_schedule_store
from app.core.dependencies import require_super_admin
from app.domain.auth_models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/scheduler", tags=["scheduler"])


class SchedulerTriggerRequest(BaseModel):
    env: str | None = None
    datasource: DatasourceType
    table_name: str
    run_mode: RunMode = RunMode.full
    requested_by: str = "scheduler"
    connection_id: str | None = None


class AnomalyTriggerRequest(BaseModel):
    env: str
    anomaly_rule_id: str
    requested_by: str = "scheduler"


@router.post("/trigger/table")
async def trigger_table_run(
    request: Request,
    body: Any = None,
    x_scheduler_token: str | None = Header(None, alias="X-Scheduler-Token")
) -> dict[str, Any]:
    """
    Trigger a table-level run. Intended for Cloud Scheduler (Pub/Sub push or HTTP).
    """
    settings = get_settings()
    
    # 1. Security Check: Validate Scheduler Token
    expected_token = settings.scheduler_secret_token
    if not expected_token or x_scheduler_token != expected_token:
        logger.warning(f"Unauthorized scheduler trigger attempt from {request.client.host}")
        raise HTTPException(status_code=401, detail="Invalid scheduler token")

    raw_body = await request.json()
    payload = _decode_payload(raw_body)
    try:
        trigger_req = SchedulerTriggerRequest(**payload)
    except Exception as e:
        logger.error(f"Invalid table trigger payload: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    
    # 2. Scheduler mode check — APScheduler (dev) or Databricks Workflow (prod)
    from app.services.platform.native_mode import use_apscheduler, use_workflow_scheduler

    if not use_apscheduler() and not use_workflow_scheduler():
        msg = "No scheduler backend is enabled."
        logger.warning(f"Rejecting trigger for {trigger_req.datasource}/{trigger_req.table_name}: {msg}")
        raise HTTPException(status_code=503, detail=msg)

    # 3. Health Check Guard (New)
    from app.services.scheduler.table_scheduler import _is_backend_healthy
    if not _is_backend_healthy():
        msg = "Backend is not healthy (health check failed). Trigger rejected."
        logger.warning(f"Rejecting trigger for {trigger_req.datasource}/{trigger_req.table_name}: {msg}")
        raise HTTPException(status_code=503, detail=msg)

    logger.info(f"Received table trigger for {trigger_req.datasource}/{trigger_req.table_name}")
    
    try:
        from app.services.dq_runner import run_table_checks
        from app.domain.schemas import ExecutionRequest
        
        exec_req = ExecutionRequest(
            table_name=trigger_req.table_name,
            datasource=trigger_req.datasource,
            run_mode=trigger_req.run_mode,
            connection_id=payload.get("connection_id"),
        )
        result = run_table_checks(exec_req)
        return {"status": "success", "result": result}
    except Exception as e:
        logger.exception("Failed to trigger table execution from scheduler")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/trigger/anomaly")
async def trigger_anomaly_run(
    request: Request,
    body: Any = None,
    x_scheduler_token: str | None = Header(None, alias="X-Scheduler-Token")
) -> dict[str, Any]:
    """
    Trigger an anomaly rule assessment. Intended for Cloud Scheduler.
    """
    settings = get_settings()
    
    # 1. Security Check
    expected_token = settings.scheduler_secret_token
    if not expected_token or x_scheduler_token != expected_token:
        logger.warning(f"Unauthorized anomaly trigger attempt from {request.client.host}")
        raise HTTPException(status_code=401, detail="Invalid scheduler token")

    raw_body = await request.json()
    payload = _decode_payload(raw_body)
    try:
        trigger_req = AnomalyTriggerRequest(**payload)
    except Exception as e:
        logger.error(f"Invalid anomaly trigger payload: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    
    # 2. Global Scheduler Flag Check
    if not settings.enable_background_scheduler:
        msg = "Background schedulers are DISABLED (ENABLE_BACKGROUND_SCHEDULER=False)."
        logger.warning(f"Rejecting anomaly trigger for {trigger_req.anomaly_rule_id}: {msg}")
        raise HTTPException(status_code=503, detail=msg)

    # 3. Health Check Guard (New)
    from app.services.scheduler.anomaly_scheduler import _is_backend_healthy
    if not _is_backend_healthy():
        msg = "Backend is not healthy (health check failed). Anomaly trigger rejected."
        logger.warning(f"Rejecting anomaly trigger for {trigger_req.anomaly_rule_id}: {msg}")
        raise HTTPException(status_code=503, detail=msg)

    logger.info(f"Received anomaly trigger for rule_id={trigger_req.anomaly_rule_id}")
    
    try:
        from app.services.scheduler.anomaly_scheduler import run_anomaly_rule_now
        result = run_anomaly_rule_now(trigger_req.anomaly_rule_id)
        return {"status": "success", "result": result}
    except Exception as e:
        logger.exception("Failed to trigger anomaly execution from scheduler")
        raise HTTPException(status_code=500, detail=str(e))


def _decode_payload(raw_body: Any) -> dict[str, Any]:
    """Helper to extract payload from raw JSON or Pub/Sub push wrap."""
    if isinstance(raw_body, dict) and "message" in raw_body and "data" in raw_body["message"]:
        import base64
        try:
            data_str = base64.b64decode(raw_body["message"]["data"]).decode("utf-8")
            return json.loads(data_str)
        except Exception:
            raise HTTPException(status_code=400, detail="Failed to decode Pub/Sub wrap")
    return raw_body if isinstance(raw_body, dict) else {}


class LineageBqConnectionTriggerRequest(BaseModel):
    connection_id: str
    source: str = "config"
    schema_filter: str | None = None
    max_tables: int | None = None


@router.post("/trigger/lineage-bq-connection")
async def trigger_lineage_bq_connection_refresh(
    request: Request,
    body: LineageBqConnectionTriggerRequest,
    x_scheduler_token: str | None = Header(None, alias="X-Scheduler-Token"),
) -> dict[str, Any]:
    """
    Bulk BigQuery table lineage refresh for one connection (scheduled ops).
    Same auth as ``/trigger/lineage-full`` (X-Scheduler-Token).
    """
    settings = get_settings()
    expected_token = settings.scheduler_secret_token
    if not expected_token or x_scheduler_token != expected_token:
        logger.warning("Unauthorized BQ lineage scheduler trigger from %s", request.client.host)
        raise HTTPException(status_code=401, detail="Invalid scheduler token")

    if not settings.enable_background_scheduler:
        raise HTTPException(
            status_code=503,
            detail="Background schedulers are DISABLED (ENABLE_BACKGROUND_SCHEDULER=False).",
        )

    try:
        import asyncio
        from app.services.dashboard.lineage_refresh_connection_job import (
            execute_bigquery_connection_lineage_refresh,
        )
        from app.services.lineage.extractors.bigquery_table_catalog import TableSource

        src: TableSource = "catalog" if (body.source or "").strip().lower() == "catalog" else "config"

        def _run() -> dict[str, Any]:
            return execute_bigquery_connection_lineage_refresh(
                body.connection_id.strip(),
                source=src,
                schema_filter=body.schema_filter,
                max_tables=body.max_tables,
                reason="scheduled_http",
            ).to_dict()

        stats = await asyncio.to_thread(_run)
        return {"status": "success", "stats": stats}
    except Exception as e:
        logger.exception("BQ connection lineage scheduler trigger failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/trigger/lineage-full")
async def trigger_lineage_full_refresh(
    request: Request,
    x_scheduler_token: str | None = Header(None, alias="X-Scheduler-Token"),
) -> dict[str, Any]:
    """
    Run global dashboard → table lineage extraction (same as POST /lineage/refresh-all).
    Intended for Cloud Scheduler HTTP or internal ops; uses scheduler token auth.
    """
    settings = get_settings()
    expected_token = settings.scheduler_secret_token
    if not expected_token or x_scheduler_token != expected_token:
        logger.warning("Unauthorized lineage scheduler trigger from %s", request.client.host)
        raise HTTPException(status_code=401, detail="Invalid scheduler token")

    if not settings.enable_background_scheduler:
        raise HTTPException(
            status_code=503,
            detail="Background schedulers are DISABLED (ENABLE_BACKGROUND_SCHEDULER=False).",
        )

    try:
        import asyncio
        from app.services.dashboard_lineage_service import lineage_sync_service

        stats = asyncio.run(lineage_sync_service.extract_all_lineage("scheduled_http"))
        return {"status": "success", "stats": stats}
    except Exception as e:
        logger.exception("Lineage full refresh trigger failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/jobspec/{datasource}/{table_name}")
def get_job_spec(datasource: DatasourceType, table_name: str, _admin: User = Depends(require_super_admin)) -> dict[str, Any]:
    """
    Return the Cloud Scheduler job specification for a table.
    """
    store = get_schedule_store()
    schedule = store.get_schedule(datasource.value, table_name)
    
    if not schedule:
        raise HTTPException(status_code=404, detail="No schedule found for this table.")
    
    settings = get_settings()
    gcp = settings.gcp
    env = gcp.environment.value
    
    # Construct recommended payload
    payload = {
        "env": env,
        "datasource": datasource.value,
        "table_name": table_name,
        "run_mode": "full",
        "requested_by": "scheduler"
    }
    
    # Determine cron
    cron = schedule.get("cron_expression")
    if not cron:
        freq = schedule.get("frequency", "daily")
        time_str = schedule.get("time", "00:00")
        hh, mm = time_str.split(":")
        if freq == "daily":
            cron = f"{mm} {hh} * * *"
        elif freq == "hourly":
            cron = f"{mm} * * * *"
        else:
            cron = "0 0 * * *"
            
    headers = {}
    if settings.scheduler_secret_token:
        headers["X-Scheduler-Token"] = settings.scheduler_secret_token
            
    return {
        "job_name": f"dq-run-{env}-{datasource.value}-{table_name.replace('.', '-')}",
        "schedule": cron,
        "timezone": schedule.get("timezone", "UTC"),
        "target": {
            "type": "pubsub",
            "topic": gcp.pubsub_scheduler_topic,
            "payload": payload,
            "headers": headers
        },
        "description": f"Scheduled DQ run for {datasource.value}.{table_name} ({env})"
    }


@router.post("/workflows/tick")
async def workflow_scheduler_tick(
    request: Request,
    x_scheduler_token: str | None = Header(None, alias="X-Scheduler-Token"),
) -> dict[str, Any]:
    """
    Databricks Workflow entrypoint: enqueue due schedules and process queue batch.
    Secured with X-Scheduler-Token (same as table trigger).
    """
    from app.services.platform.native_mode import use_workflow_scheduler
    from app.services.databricks.workflow_scheduler import publish_due_table_runs, process_queue_batch

    settings = get_settings()
    expected_token = settings.scheduler_secret_token
    if not expected_token or x_scheduler_token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid scheduler token")
    if not use_workflow_scheduler():
        raise HTTPException(status_code=503, detail="Workflow scheduler is not active on this deployment.")

    queued = publish_due_table_runs()
    processed = process_queue_batch(max_messages=20)
    return {
        "status": "ok",
        "queued": len(queued),
        "processed": processed,
        "message_ids": queued,
    }
