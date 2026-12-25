"""
Table-level scheduler using APScheduler.

Loads schedule configs from the active platform store and runs execute_table_checks
at configured times (cron or daily HH:MM). Persists results the same as manual execution.
Maximum 5 minutes per table run for scheduled execution.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from typing import Any

SCHEDULER_TABLE_RUN_TIMEOUT_SEC = 300  # 5 minutes max per table run

from app.core.config import get_settings
from app.domain.models import DatasourceType
from app.domain.schemas import ExecutionRequest, RunMode
from app.services.platform.store_factory import (
    get_schedule_store,
    get_anomaly_store,
    get_results_store,
    get_summary_store,
    get_connections_store
)
from app.services.dq_runner import run_table_checks

logger = logging.getLogger(__name__)


def _should_verify_job_dependency(dependency_config: dict[str, Any] | None, table_datasource: str) -> bool:
    """True when external job/pipeline gating is configured."""
    from app.services.dependency.config import should_verify_external_dependency

    return should_verify_external_dependency(dependency_config, table_datasource)


_scheduler = None
_job_ids: dict[tuple[str, str], str] = {}  # (datasource, table_name) -> job_id


@dataclass
class TableScheduleConfig:
    """Schedule configuration for a table."""

    table_name: str
    datasource: str
    enabled: bool
    frequency: str  # "daily" or "cron"
    time: str  # "HH:MM" for daily
    cron_expression: str | None = None


def _run_scheduled_table_checks(datasource: str, table_name: str) -> None:
    """
    Execute all enabled rules for a table and persist results (same as manual execution).
    No sensitive data in logs; log execution_id and status only.
    """
    from app.services.anomaly_detector import recompute_anomalies_for_table
    from app.services.results_store import persist_run

    settings = get_settings()
    
    # Execution Guard: Only run if scheduler is enabled in settings
    if not settings.enable_background_scheduler:
        logger.warning(
            "Scheduled run BLOCKED for table=%s datasource=%s because ENABLE_BACKGROUND_SCHEDULER=False",
            table_name, datasource
        )
        return

    # Health Check Guard: Verify backend is healthy before executing
    if not _is_backend_healthy():
        msg = f"Scheduled run SKIPPED for {table_name}: Backend is not healthy (health check failed)."
        logger.warning(msg)
        persist_skipped_run(
            datasource,
            table_name,
            f"Skipped because of scheduler health check. {msg}",
            dependency_skip_type="scheduler_health",
        )
        return

    env = settings.environment.value
    ds = datasource
    tn = table_name

    try:
        ds_enum = DatasourceType(ds) if isinstance(ds, str) else ds
    except ValueError:
        logger.warning("Skipping scheduled run for unknown datasource: %s", ds)
        return

    # Resolve connection_id and check dependencies:
    connection_id = None
    dependency_config = None
    try:
        from app.services.platform.store_factory import get_config_store, get_schedule_store
        
        # Priority 1: Check ScheduleStore (where it's configured in UI)
        sch = get_schedule_store().get_schedule(ds, tn)
        if sch and sch.get("dependency_config"):
            dependency_config = sch["dependency_config"]

        # Priority 2: Check TableConfig (fallback)
        item = get_config_store().get_table_config(env, ds, tn)
        if item and "config_json" in item:
            cfg_json = item["config_json"]
            connection_id = cfg_json.get("connection_id")
            if not dependency_config:
                dependency_config = cfg_json.get("dependency_config")
    except Exception as e:
        logger.debug(f"Failed to lookup config for {tn} during scheduled run setup: {e}")

    # Job Dependency Check (Cloud Run, Databricks jobs, etc. — see evaluate_dependency_for_scheduler)
    if _should_verify_job_dependency(dependency_config, ds):
        active_cid = connection_id or get_connections_store().get_active_connection_id(ds, env)
        from app.services.dependency.service import evaluate_dependency_for_scheduler

        dep_eval = evaluate_dependency_for_scheduler(
            table_datasource=ds,
            dependency_config=dependency_config,
            connection_id=active_cid,
        )
        if not dep_eval.satisfied:
            logger.info(
                "Skipping scheduled run for table=%s datasource=%s: %s",
                tn,
                ds,
                dep_eval.reason,
            )
            persist_skipped_run(
                ds,
                tn,
                dep_eval.reason,
                dependency_skip_type="job_dependency",
                dependency_metadata=dep_eval.dependency_metadata,
            )
            return

    # 2. Fallback to active connection_id for this datasource
    if not connection_id:
        connection_id = get_connections_store().get_active_connection_id(ds, env)
        
    if not connection_id:
        logger.warning(
            "Skipping scheduled run for table=%s datasource=%s: no connection_id in config and no active connection configured. "
            "Set an active connection in the Integrations tab or sync the table again.",
            tn, ds
        )
        return

    req = ExecutionRequest(
        table_name=tn,
        datasource=ds_enum,
        run_mode=RunMode.full,
        connection_id=connection_id,
    )
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(run_table_checks, req)
            result = future.result(timeout=SCHEDULER_TABLE_RUN_TIMEOUT_SEC)
    except FuturesTimeoutError:
        logger.warning(
            "Scheduled run timed out after %s seconds for table=%s datasource=%s",
            SCHEDULER_TABLE_RUN_TIMEOUT_SEC, tn, ds,
        )
        return
    except ValueError as e:
        logger.warning("Scheduled run failed (config/table): %s", e)
        return
    except Exception as e:
        logger.exception("Scheduled run failed for %s/%s", ds, tn)
        return

    execution_id = str(result.execution_id)
    logger.info(
        "Scheduled run completed table=%s datasource=%s execution_id=%s status=ok dq_score=%.1f",
        tn, ds, execution_id, float(result.dq_score),
    )

    from app.services.post_run_queue import run_post_table_execution_tasks_sync

    try:
        run_post_table_execution_tasks_sync(req, result)
    except Exception:
        logger.warning("Post-run tasks failed for scheduled run table=%s", tn, exc_info=False)


def _skipped_run_rule_details(
    reason: str,
    expectation: str,
    *,
    dependency_skip_type: str | None,
    upstream_rules_failed: bool | None,
    dependency_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Structured fields for UI / APIs alongside the full human-readable `reason` (`error`)."""
    d: dict[str, Any] = {"error": reason, "expectation": expectation}
    if dependency_metadata:
        d.update(dependency_metadata)
    if dependency_skip_type:
        d["dependency_skip_type"] = dependency_skip_type
    if upstream_rules_failed is not None:
        d["upstream_rules_failed"] = upstream_rules_failed
    if dependency_skip_type == "job_dependency":
        d["skip_reason_category"] = "job_dependency"
        d["skip_reason_summary"] = (
            "Skipped because the configured job/pipeline dependency was not satisfied."
        )
    elif dependency_skip_type == "upstream_table_dependency":
        d["skip_reason_category"] = "upstream_table_dependency"
        if upstream_rules_failed:
            d["skip_reason_summary"] = (
                "Skipped because a linked upstream table's latest DQ run has failing rules."
            )
        else:
            d["skip_reason_summary"] = (
                "Skipped because a linked upstream table did not pass the upstream table health gate "
                "(missing DQ run or rule outcomes could not be verified)."
            )
    elif dependency_skip_type == "scheduler_health":
        d["skip_reason_category"] = "scheduler_health"
        d["skip_reason_summary"] = "Skipped because the scheduler health check failed."
    return d


def _dependency_check_expectation(dependency_skip_type: str | None) -> str:
    if dependency_skip_type == "job_dependency":
        return "JobPipelineDependency"
    if dependency_skip_type == "upstream_table_dependency":
        return "UpstreamTableDependency"
    if dependency_skip_type == "scheduler_health":
        return "SchedulerHealthCheck"
    return "ScheduleGate"


def persist_skipped_run(
    datasource: str,
    table_name: str,
    reason: str,
    *,
    dependency_skip_type: str | None = None,
    upstream_rules_failed: bool | None = None,
    dependency_metadata: dict[str, Any] | None = None,
) -> None:
    """
    Record a skipped execution in the results and summary stores.

    dependency_skip_type: job_dependency | upstream_table_dependency | scheduler_health
    upstream_rules_failed: when type is upstream_table_dependency, True if FAIL/ERROR rules on upstream.
    """
    from uuid import uuid4
    from datetime import datetime, timezone
    from app.domain.schemas import ExecutionRequest, TableRunResult, RuleResult, RuleStatus
    from app.services.results_store import persist_run

    exec_id = uuid4()
    now = datetime.now(timezone.utc)
    dep_exp = _dependency_check_expectation(dependency_skip_type)

    from app.services.config_store import load_table_config, save_table_config, update_rule_status
    from app.domain.models import DatasourceType
    from app.services.results.rule_results_store import RuleExecutionResult, save_rule_result

    try:
        dse = DatasourceType(datasource) if isinstance(datasource, str) else datasource
    except ValueError:
        dse = datasource

    cfg = load_table_config(dse, table_name)
    connection_id = str(getattr(cfg, "connection_id", None) or "") or None if cfg else None

    req = ExecutionRequest(
        table_name=table_name,
        datasource=datasource,
        run_mode="scheduled",
        connection_id=connection_id,
    )

    rr = RuleResult(
        rule_id="DEPENDENCY_CHECK",
        status=RuleStatus.SKIPPED,
        details=_skipped_run_rule_details(
            reason,
            dep_exp,
            dependency_skip_type=dependency_skip_type,
            upstream_rules_failed=upstream_rules_failed,
        ),
    )

    rule_results = []

    if cfg:
        for r in cfg.rules:
            if not r.enabled:
                continue

            details = _skipped_run_rule_details(
                reason,
                r.expectation,
                dependency_skip_type=dependency_skip_type,
                upstream_rules_failed=upstream_rules_failed,
                dependency_metadata=dependency_metadata,
            )
            rule_results.append(
                RuleResult(
                    rule_id=r.rule_id,
                    status=RuleStatus.SKIPPED,
                    details=details,
                )
            )

            try:
                save_rule_result(
                    RuleExecutionResult(
                        execution_id=exec_id,
                        datasource=datasource,
                        table_name=table_name,
                        connection_id=connection_id,
                        rule_id=r.rule_id,
                        expectation=r.expectation,
                        status="SKIPPED",
                        execution_ts=now,
                        details_json=details,
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to save rule execution result for {r.rule_id}: {e}")
    else:
        rule_results.append(rr)

    res = TableRunResult(
        execution_id=exec_id,
        execution_ts=now,
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
        dq_score=0.0,
        rule_results=rule_results,
    )

    try:
        from app.domain.history_models import RuleRunHistoryEntry, HistoryStatus, LaunchType
        from app.services.history_store import save_history_entry

        for rr_item in rule_results:
            if rr_item.rule_id == "DEPENDENCY_CHECK":
                continue

            det = rr_item.details or {}
            history_entry = RuleRunHistoryEntry(
                run_id=str(exec_id),
                rule_id=rr_item.rule_id,
                table_name=table_name,
                connection_id=connection_id,
                run_as="system",
                launch_type=LaunchType.SCHEDULER,
                status=HistoryStatus.SKIPPED,
                warehouse_type=datasource,
                expectation_type=(det.get("expectation") or "Unknown"),
                error_message=reason,
                explanation=reason,
                start_time=now,
                end_time=now,
                duration_seconds=0.0,
            )
            save_history_entry(history_entry)
    except Exception as e:
        logger.warning(f"Failed to save history entry for skipped run: {e}")

    try:
        persist_run(req, res)

        env = get_settings().environment.value
        get_summary_store().upsert_latest_summary(
            env=env,
            datasource=datasource,
            table_name=table_name,
            latest_execution_id=str(exec_id),
            latest_ts=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            latest_dq_score=0.0,
            fail_count_24h=0,
            anomaly_open_count=0,
            trend_7d=[],
        )

        if cfg:
            updates = [
                {
                    "rule_id": rr_item.rule_id,
                    "last_status": "SKIPPED",
                    "last_run": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                for rr_item in rule_results
                if rr_item.rule_id != "DEPENDENCY_CHECK"
            ]
            if updates:
                new_cfg = update_rule_status(cfg, updates)
                save_table_config(new_cfg)

    except Exception as e:
        logger.warning(f"Failed to persist skipped run record: {e}")


def _config_to_cron(config: dict[str, Any]) -> str:
    """
    Convert schedule config to cron expression.
    frequency: daily -> minute hour * * *; hourly -> 0 * * * *; weekly -> minute hour * * dow; custom -> cron_expression.
    """
    freq = (config.get("frequency") or "daily").lower()
    cron = (config.get("cron_expression") or "").strip()
    if freq == "custom" and cron:
        return cron
    time_str = config.get("time") or "00:00"
    parts = time_str.strip().split(":")
    hour = int(parts[0]) if parts else 0
    minute = int(parts[1]) if len(parts) > 1 else 0
    if freq == "hourly":
        return f"{minute} * * * *"
    if freq == "weekly":
        dow = config.get("day_of_week", "0")
        try:
            dow = str(int(dow))
        except (TypeError, ValueError):
            dow = "0"
        return f"{minute} {hour} * * {dow}"
    return f"{minute} {hour} * * *"


def _job_id(datasource: str, table_name: str) -> str:
    return f"dq_table_{datasource}_{table_name}".replace(".", "_").replace("/", "_")


def get_scheduler() -> Any:
    """Return the global APScheduler BackgroundScheduler instance (lazy init)."""
    global _scheduler
    if _scheduler is None:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler()
    return _scheduler


def start_scheduler() -> None:
    """Start the scheduler and load all enabled table schedules (local dev only)."""
    from app.services.platform.native_mode import use_apscheduler

    if not use_apscheduler():
        logger.info("APScheduler disabled — production uses Databricks Workflows.")
        return
    s = get_scheduler()
    if not s.running:
        s.start()
        logger.info("Table scheduler started.")
    reload_schedules()
    try:
        from app.services.scheduler.lineage_scheduler import register_lineage_scheduler_job

        register_lineage_scheduler_job(s)
    except Exception as e:
        logger.warning("Lineage scheduler registration failed: %s", e)


def stop_scheduler() -> None:
    """Stop the scheduler (e.g. on app shutdown)."""
    global _scheduler, _job_ids
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _job_ids = {}
        logger.info("Table scheduler stopped.")


def reload_schedules() -> None:
    """Load enabled schedules from store and sync APScheduler jobs."""
    s = get_scheduler()
    schedules = get_schedule_store().list_schedules(enabled_only=True)
    existing_keys = set(_job_ids.keys())
    current_keys = set()

    for rec in schedules:
        ds = rec.get("datasource") or ""
        tn = rec.get("table_name") or ""
        if not ds or not tn:
            continue
        key = (ds, tn)
        current_keys.add(key)
        job_id = _job_id(ds, tn)
        cron = _config_to_cron(rec)
        trigger_kw = _cron_to_trigger(cron, rec)
        if key in existing_keys:
            try:
                s.reschedule_job(_job_ids[key], trigger="cron", **trigger_kw)
            except Exception as e:
                logger.warning("Could not reschedule job %s: %s", job_id, e)
            continue
        try:
            s.add_job(
                _run_scheduled_table_checks,
                trigger="cron",
                id=job_id,
                args=[ds, tn],
                **trigger_kw,
            )
            _job_ids[key] = job_id
        except Exception as e:
            logger.warning("Could not add scheduled job %s: %s", job_id, e)

    for key in existing_keys - current_keys:
        jid = _job_ids.pop(key, None)
        if jid:
            try:
                s.remove_job(jid)
            except Exception:
                pass

    try:
        from app.services.scheduler.lineage_scheduler import register_lineage_scheduler_job

        register_lineage_scheduler_job(s)
    except Exception as e:
        logger.warning("Lineage scheduler registration failed: %s", e)


def _get_timezone(config: dict[str, Any]) -> Any:
    """Return zoneinfo timezone from config timezone string, or None for UTC."""
    tz_str = (config.get("timezone") or "UTC").strip()
    if not tz_str:
        tz_str = "UTC"
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz_str)
    except Exception:
        try:
            import pytz
            return pytz.timezone(tz_str)
        except Exception:
            return None


def _cron_to_trigger(cron: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parse 'minute hour * * *' into APScheduler cron trigger kwargs; include timezone if config provided."""
    parts = cron.split()
    if len(parts) < 5:
        out = {"minute": "0", "hour": "0", "day": "*", "month": "*", "day_of_week": "*"}
    else:
        out = {
            "minute": parts[0],
            "hour": parts[1],
            "day": parts[2],
            "month": parts[3],
            "day_of_week": parts[4],
        }
    if config:
        tz = _get_timezone(config)
        if tz is not None:
            out["timezone"] = tz
    return out


def schedule_table_job(datasource: str, table_name: str, config: dict[str, Any]) -> None:
    """
    Add or update a single table job (call after saving schedule config).
    Config: enabled, frequency, time, cron_expression.
    """
    from app.services.platform.native_mode import use_apscheduler, use_workflow_scheduler

    if use_workflow_scheduler():
        from app.services.databricks.workflow_scheduler import register_schedule_for_workflow

        register_schedule_for_workflow(datasource, table_name, config)
        return

    if not use_apscheduler():
        return
    if not config.get("enabled", True):
        remove_table_job(datasource, table_name)
        return
    s = get_scheduler()
    if not s.running:
        s.start()
        logger.info("Table scheduler started (lazy init from schedule_table_job).")
    job_id = _job_id(datasource, table_name)
    key = (datasource, table_name)
    cron = _config_to_cron(config)
    trigger_kw = _cron_to_trigger(cron, config)
    if key in _job_ids:
        try:
            s.reschedule_job(_job_ids[key], trigger="cron", **trigger_kw)
        except Exception:
            s.remove_job(_job_ids[key], jobstore=None)
            _job_ids.pop(key, None)
    try:
        s.add_job(
            _run_scheduled_table_checks,
            trigger="cron",
            id=job_id,
            args=[datasource, table_name],
            **trigger_kw,
        )
        _job_ids[key] = job_id
    except Exception as e:
        logger.warning("Could not add scheduled job %s: %s", job_id, e)


def remove_table_job(datasource: str, table_name: str) -> None:
    """Remove the scheduled job for this table."""
    s = get_scheduler()
    key = (datasource, table_name)
    jid = _job_ids.pop(key, None)
    if jid:
        try:
            s.remove_job(jid)
        except Exception:
            pass


def _is_backend_healthy() -> bool:
    """Verify if the backend API is healthy by pinging the local health endpoint."""
    settings = get_settings()
    host = "127.0.0.1" if settings.host == "0.0.0.0" else settings.host
    url = f"http://{host}:{settings.port}/health"
    try:
        import requests
        # Use configurable timeout (def: 10s)
        resp = requests.get(url, timeout=settings.scheduler_health_check_timeout)
        return resp.status_code == 200
    except Exception as e:
        logger.debug(f"Health check failed for {url}: {e}")
        return False


def get_scheduler_jobs(connection_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Return list of active scheduled jobs (using Storage as source of truth)."""
    s = get_scheduler()
    
    # Fetch from store to ensure visibility even if scheduler is OFF
    schedules = get_schedule_store().list_schedules(enabled_only=False)
    
    # To filter by connection_id, we need to resolve it for each table
    # We'll batch fetch configs per datasource to be efficient
    ds_configs: dict[str, dict[str, str]] = {} # ds -> {tn: connection_id}

    from app.core.config import get_settings
    env = get_settings().environment.value
    from app.services.platform.store_factory import get_config_store
    
    out = []
    for rec in schedules:
        ds = rec.get("datasource") or ""
        tn = rec.get("table_name") or ""
        if not ds or not tn: continue
        
        # Resolve connection_id for filtering
        if ds not in ds_configs:
            configs = get_config_store().list_tables(env, ds)
            ds_configs[ds] = {
                c.get("table_name", ""): (c.get("config_json") or {}).get("connection_id")
                for c in configs or []
            }
        
        cid = ds_configs[ds].get(tn)
        if not cid:
            try:
                from app.services.platform.store_factory import get_connections_store

                cid = get_connections_store().get_active_connection_id(ds, env)
            except Exception:
                pass
        # Only filter when we know the table's connection; unknown cid must not hide rows.
        if connection_ids and cid is not None and cid not in connection_ids:
            continue

        job_id = _job_id(ds, tn)
        job = s.get_job(job_id) if s.running else None

        dep = rec.get("dependency_config") or {}
        job_id_dep = str(dep.get("dependency_identifier") or dep.get("job_id") or "").strip()
        job_dep_on = dep.get("job_enabled") is not False and bool(job_id_dep)
        out.append({
            "job_id": job_id,
            "datasource": ds,
            "table_name": tn,
            "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None,
            "enabled": rec.get("enabled", True),
            "type": "table",
            "connection_id": cid,
            "frequency": rec.get("frequency"),
            "schedule_time": rec.get("time"),
            "timezone": rec.get("timezone") or "UTC",
            "dependency_job": job_dep_on,
        })
        
    return sorted(out, key=lambda x: (not x["enabled"], x["datasource"], x["table_name"]))
