"""
Anomaly rule scheduler using APScheduler.

Loads enabled anomaly rules from the active platform store and runs them at configured times.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.core.config import get_settings
from app.domain.anomaly_models import AnomalyObservation, AnomalyRuleConfig, AnomalyStatus, ScheduleFrequency
from app.domain.models import DatasourceType
from app.services.platform.store_factory import (
    get_anomaly_rules_store,
    get_anomaly_observations_store,
    get_connections_store
)
from app.services.anomaly import auto_threshold
from app.services.anomaly_evaluator import evaluate_anomaly
from app.services.anomaly_sql_executor import AnomalySqlExecutionError, execute_single_value_sql

logger = logging.getLogger(__name__)

_scheduler = None
_job_ids: dict[str, str] = {}  # anomaly_rule_id -> job_id


def get_scheduler() -> Any:
    """Return the global APScheduler BackgroundScheduler instance (lazy init)."""
    global _scheduler
    if _scheduler is None:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler()
    return _scheduler


def _store_error_observation(
    anomaly_rule_id: str,
    rule_dict: dict[str, Any],
    reason_code: str,
    error_message: str,
    start_ts: datetime,
) -> None:
    """Store an ERROR observation so run-now always has something to return."""
    execution_ts = datetime.now(timezone.utc)
    duration_ms = int((execution_ts - start_ts).total_seconds() * 1000)
    config = rule_dict.get("config_json") or {}
    if isinstance(config, dict):
        metric_name = config.get("metric_name") or "?"
        expected_min = config.get("expected_min", 0.0)
        expected_max = config.get("expected_max", 0.0)
        ds_raw = config.get("datasource") or rule_dict.get("datasource") or "databricks"
    else:
        metric_name, expected_min, expected_max = "?", 0.0, 0.0
        ds_raw = rule_dict.get("datasource") or "databricks"
    try:
        datasource = DatasourceType(ds_raw) if isinstance(ds_raw, str) else ds_raw
    except (ValueError, TypeError):
        datasource = DatasourceType.databricks
    obs = AnomalyObservation(
        observation_id=uuid4(),
        anomaly_rule_id=anomaly_rule_id,
        datasource=datasource,
        metric_name=metric_name,
        observed_value=0.0,
        threshold_low=None,
        threshold_high=None,
        status=AnomalyStatus.ERROR,
        reason_code=reason_code,
        recommendation_text=None,
        anomaly_score=None,
        is_in_training_set=False,
        z_score=None,
        deviation_pct=None,
        execution_ts=execution_ts,
        execution_duration_ms=duration_ms,
        details_json={"error": error_message},
        expected_min=expected_min,
        expected_max=expected_max,
    )
    get_anomaly_observations_store().put_observation(obs)


def _run_anomaly_rule(anomaly_rule_id: str, force_run: bool = False) -> None:
    """
    Execute an anomaly rule: run SQL, evaluate, store observation.
    No sensitive data in logs; log rule_id and status only.
    When force_run=True (e.g. manual run-now), executes even if rule is disabled.
    """
    from app.services.platform.store_factory import get_anomaly_rules_store, get_anomaly_observations_store

    settings = get_settings()
    
    if not settings.enable_background_scheduler and not force_run:
        logger.warning(
            "Scheduled run BLOCKED for anomaly_rule=%s because ENABLE_BACKGROUND_SCHEDULER=False",
            anomaly_rule_id
        )
        return

    # Health Check Guard: Verify backend is healthy before executing
    if not force_run and not _is_backend_healthy():
        logger.warning("Scheduled anomaly run SKIPPED for %s: Backend is not healthy.", anomaly_rule_id)
        return

    start_ts = datetime.now(timezone.utc)

    try:
        # Load rule config
        rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
        if not rule_dict:
            logger.warning("Anomaly rule not found: %s", anomaly_rule_id)
            return

        config_json = rule_dict.get("config_json")
        if not config_json:
            logger.warning("Anomaly rule %s has no config_json", anomaly_rule_id)
            _store_error_observation(
                anomaly_rule_id, rule_dict, "CONFIG_MISSING", "Rule has no config_json", start_ts
            )
            return

        # Parse rule config
        try:
            rule = AnomalyRuleConfig(**config_json)
        except Exception as e:
            logger.warning("Failed to parse anomaly rule %s: %s", anomaly_rule_id, e)
            _store_error_observation(
                anomaly_rule_id, rule_dict, "CONFIG_INVALID", str(e), start_ts
            )
            return

        if not rule.enabled and not force_run:
            logger.debug("Anomaly rule %s is disabled, skipping", anomaly_rule_id)
            _store_error_observation(
                anomaly_rule_id, rule_dict, "RULE_DISABLED", "Rule is disabled", start_ts
            )
            return

        # Resolve connection_id:
        # 1. Check rule config
        connection_id = rule.connection_id
        
        # 2. Fallback to active connection_id for this datasource
        if not connection_id:
            connection_id = get_connections_store().get_active_connection_id(rule.datasource.value, settings.environment.value)
            
        if not connection_id:
            logger.warning(
                "Skipping anomaly rule %s for datasource=%s: no connection_id in rule and no active connection configured. "
                "Set an active connection in the Integrations tab.",
                anomaly_rule_id, rule.datasource.value
            )
            _store_error_observation(
                anomaly_rule_id, rule_dict, "NO_CONNECTION", 
                "No active connection configured. Set an active connection in the Integrations tab.", start_ts
            )
            return

        # Execute SQL
        try:
            observed_value = execute_single_value_sql(rule.datasource, rule.sql, connection_id)
        except AnomalySqlExecutionError as e:
            logger.warning("SQL execution failed for anomaly rule %s: %s", anomaly_rule_id, str(e))
            # Store ERROR observation
            execution_ts = datetime.now(timezone.utc)
            duration_ms = int((execution_ts - start_ts).total_seconds() * 1000)
            obs = AnomalyObservation(
                observation_id=uuid4(),
                anomaly_rule_id=anomaly_rule_id,
                datasource=rule.datasource,
                metric_name=rule.metric_name,
                observed_value=0.0,  # Placeholder
                expected_min=rule.expected_min,
                expected_max=rule.expected_max,
                status=AnomalyStatus.ERROR,
                reason_code="SQL_EXECUTION_ERROR",
                recommendation_text=None,
                z_score=None,
                deviation_pct=None,
                execution_ts=execution_ts,
                execution_duration_ms=duration_ms,
                details_json={"error": str(e)},
            )
            get_anomaly_observations_store().put_observation(obs)
            return
        except Exception as e:
            logger.exception("Unexpected error executing anomaly rule %s", anomaly_rule_id)
            execution_ts = datetime.now(timezone.utc)
            duration_ms = int((execution_ts - start_ts).total_seconds() * 1000)
            obs = AnomalyObservation(
                observation_id=uuid4(),
                anomaly_rule_id=anomaly_rule_id,
                datasource=rule.datasource,
                metric_name=rule.metric_name,
                observed_value=0.0,
                expected_min=rule.expected_min,
                expected_max=rule.expected_max,
                status=AnomalyStatus.ERROR,
                reason_code="UNEXPECTED_ERROR",
                recommendation_text=None,
                z_score=None,
                deviation_pct=None,
                execution_ts=execution_ts,
                execution_duration_ms=duration_ms,
                details_json={"error": str(e)},
            )
            get_anomaly_observations_store().put_observation(obs)
            return

        # Prepare training data from history
        history_days = max(rule.training_window_days, 30)
        history = get_anomaly_observations_store().list_observations_objs(anomaly_rule_id, days=history_days)
        training_series = auto_threshold.get_training_series(history, rule)

        # Evaluate anomaly
        eval_result = evaluate_anomaly(rule, observed_value, training_series)

        # Store observation
        execution_ts = datetime.now(timezone.utc)
        duration_ms = int((execution_ts - start_ts).total_seconds() * 1000)

        obs = AnomalyObservation(
            observation_id=uuid4(),
            anomaly_rule_id=anomaly_rule_id,
            datasource=rule.datasource,
            metric_name=rule.metric_name,
            observed_value=observed_value,
            expected_value=eval_result.expected_value,
            threshold_low=eval_result.threshold_low,
            threshold_high=eval_result.threshold_high,
            status=eval_result.status,
            reason_code=eval_result.reason_code,
            recommendation_text=eval_result.recommendation_text,
            anomaly_score=eval_result.anomaly_score,
            is_in_training_set=True, # Default to true, updated by auto_threshold later
            z_score=eval_result.z_score,
            deviation_pct=eval_result.deviation_pct,
            execution_ts=execution_ts,
            execution_duration_ms=duration_ms,
            details_json=eval_result.details_json,
            # Legacy fields for compat
            expected_min=rule.expected_min,
            expected_max=rule.expected_max,
        )
        get_anomaly_observations_store().put_observation(obs)

        # Update rule config with last trained results if successful and not ERROR
        if eval_result.status != AnomalyStatus.ERROR:
            try:
                get_anomaly_rules_store().update_rule_training_metadata(
                    anomaly_rule_id=anomaly_rule_id,
                    last_trained_ts=execution_ts,
                    low=eval_result.threshold_low if eval_result.threshold_low is not None else 0.0,
                    high=eval_result.threshold_high if eval_result.threshold_high is not None else 0.0,
                    model_version="mad_v1"
                )
            except Exception as e:
                logger.warning("Failed to update rule training metadata: %s", e)

        # Trigger alert if ALERT status (stub for now)
        if eval_result.status == AnomalyStatus.ALERT:
            logger.info("ALERT: Anomaly rule %s triggered alert (value=%.2f, reason=%s)", anomaly_rule_id, observed_value, eval_result.reason_code)
            # TODO: Implement alert hook (e.g., send to Slack, PagerDuty, etc.)

        logger.info(
            "Anomaly rule execution completed rule_id=%s status=%s value=%.2f duration_ms=%d",
            anomaly_rule_id,
            eval_result.status.value,
            observed_value,
            duration_ms,
        )

    except Exception as e:
        import traceback
        error_tb = traceback.format_exc()
        logger.exception("Failed to execute anomaly rule %s", anomaly_rule_id)
        # Store ERROR observation so run-now can return a result instead of "not found"
        try:
            rule_dict = get_anomaly_rules_store().get_anomaly_rule(anomaly_rule_id)
            if rule_dict:
                _store_error_observation(
                    anomaly_rule_id, rule_dict, "EXECUTION_ERROR", f"{str(e)}\n\n{error_tb}", start_ts
                )
        except Exception:
            pass


def _job_id(anomaly_rule_id: str) -> str:
    """Generate job ID for an anomaly rule."""
    return f"anomaly_rule_{anomaly_rule_id}"


def _schedule_to_cron(schedule: Any) -> dict[str, Any]:
    """
    Convert schedule config to APScheduler cron trigger kwargs.
    Supports frequency="daily"/"hourly" with optional time="HH:MM", or cron expression.
    """
    if isinstance(schedule, dict):
        freq = schedule.get("frequency", "daily")
        time_str = schedule.get("time")
        cron_expr = schedule.get("cron")
    else:
        freq = schedule.frequency.value if hasattr(schedule, "frequency") else "daily"
        time_str = schedule.time if hasattr(schedule, "time") else None
        cron_expr = schedule.cron if hasattr(schedule, "cron") else None

    if cron_expr:
        # Parse cron expression (format: "minute hour day month day_of_week")
        parts = cron_expr.split()
        if len(parts) == 5:
            return {
                "minute": parts[0],
                "hour": parts[1],
                "day": parts[2],
                "month": parts[3],
                "day_of_week": parts[4],
            }
        logger.warning("Invalid cron expression: %s (expected 5 parts)", cron_expr)

    if freq == "every5min":
        return {"minute": "*/5"}

    if freq == "every15min":
        return {"minute": "*/15"}

    if freq == "every30min":
        return {"minute": "*/30"}

    if freq == "hourly":
        return {"minute": 0}  # Top of every hour

    if freq == "custom":
        # Use cron_expr if provided, else fall back to midnight
        if cron_expr:
            parts = cron_expr.split()
            if len(parts) == 5:
                return {
                    "minute": parts[0],
                    "hour": parts[1],
                    "day": parts[2],
                    "month": parts[3],
                    "day_of_week": parts[4],
                }
            logger.warning("Invalid custom cron expression: %s (expected 5 parts)", cron_expr)
        return {"hour": 0, "minute": 0}

    # Daily default: 00:00 UTC if time not specified
    if freq == "daily":
        hour = 0
        minute = 0
        if time_str:
            try:
                parts = time_str.split(":")
                hour = int(parts[0])
                minute = int(parts[1]) if len(parts) > 1 else 0
            except Exception:
                logger.warning("Invalid time format: %s (expected HH:MM)", time_str)

        return {"hour": hour, "minute": minute}

    # Default: daily at midnight
    return {"hour": 0, "minute": 0}


def start_anomaly_scheduler() -> None:
    """Start the scheduler and load all enabled anomaly rules."""
    s = get_scheduler()
    if s.running:
        logger.warning("Anomaly scheduler already running")
        return

    s.start()
    logger.info("Anomaly scheduler started")
    refresh_jobs()


def stop_anomaly_scheduler() -> None:
    """Stop the scheduler."""
    s = get_scheduler()
    if s.running:
        s.shutdown(wait=False)
        logger.info("Anomaly scheduler stopped")
    _job_ids.clear()


def refresh_jobs() -> None:
    """Load enabled anomaly rules from store and sync APScheduler jobs."""
    s = get_scheduler()
    rules = get_anomaly_rules_store().list_anomaly_rules()
    enabled_rules = [r for r in rules if r.get("enabled") and r.get("config_json")]

    existing_rule_ids = set(_job_ids.keys())
    current_rule_ids = set()

    for rule_dict in enabled_rules:
        config_json = rule_dict.get("config_json")
        if not config_json:
            continue

        try:
            rule = AnomalyRuleConfig(**config_json)
        except Exception as e:
            logger.warning("Failed to parse anomaly rule %s: %s", rule_dict.get("anomaly_rule_id"), e)
            continue

        rule_id = rule.anomaly_rule_id
        current_rule_ids.add(rule_id)
        job_id = _job_id(rule_id)

        cron_kw = _schedule_to_cron(rule.schedule)

        if rule_id in existing_rule_ids:
            # Reschedule existing job
            try:
                s.reschedule_job(_job_ids[rule_id], trigger="cron", **cron_kw)
            except Exception as e:
                logger.warning("Could not reschedule anomaly job %s: %s", job_id, e)
            continue

        # Add new job
        try:
            s.add_job(
                _run_anomaly_rule,
                trigger="cron",
                id=job_id,
                args=[rule_id],
                **cron_kw,
            )
            _job_ids[rule_id] = job_id
            logger.info("Scheduled anomaly rule %s with cron: %s", rule_id, cron_kw)
        except Exception as e:
            logger.warning("Could not add anomaly job %s: %s", job_id, e)

    # Remove jobs for disabled/deleted rules
    for rule_id in existing_rule_ids - current_rule_ids:
        jid = _job_ids.pop(rule_id, None)
        if jid:
            try:
                s.remove_job(jid)
                logger.info("Removed anomaly job for rule %s", rule_id)
            except Exception:
                pass


def run_anomaly_rule_now(anomaly_rule_id: str) -> dict[str, Any]:
    """
    Execute an anomaly rule immediately (for manual trigger).
    Runs even if the rule is disabled. Returns observation dict.
    """
    _run_anomaly_rule(anomaly_rule_id, force_run=True)
    return get_anomaly_observations_store().latest_observation(anomaly_rule_id) or {}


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
    except Exception:
        return False


def get_anomaly_scheduler_jobs(connection_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Return active anomaly jobs for the UI (using Storage as source of truth)."""
    s = get_scheduler()
    
    # Get all rules from Firestore to ensure visibility even if scheduler is OFF
    rules = get_anomaly_rules_store().list_anomaly_rules()
    
    jobs = []
    for rule_dict in rules:
        config = rule_dict.get("config_json") or {}
        rule_id = rule_dict.get("anomaly_rule_id")
        if not rule_id: continue
        
        # Filter by connection_id if provided — only exclude when cid is known.
        cid = config.get("connection_id")
        if connection_ids and cid is not None and cid not in connection_ids:
            continue

        job_id = _job_id(rule_id)
        job = s.get_job(job_id) if s.running else None
        
        jobs.append({
            "job_id": job_id,
            "anomaly_rule_id": rule_id,
            "datasource": rule_dict.get("datasource") or config.get("datasource") or "databricks",
            "table_name": f"[ANOMALY] {config.get('metric_name', rule_id)}",
            "real_table_name": config.get("table_name", ""),
            "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None,
            "enabled": rule_dict.get("enabled", True),
            "type": "anomaly",
            "connection_id": cid
        })
        
    return sorted(jobs, key=lambda x: (not x["enabled"], x["datasource"], x["table_name"]))
