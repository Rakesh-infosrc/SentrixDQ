"""Table execution details for DQ-focused drilldown (Delta-backed on Databricks)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

_FAILED_STATUSES = frozenset(
    {"FAIL", "ERROR", "RULESTATUS.FAIL", "RULESTATUS.ERROR", "FAILED", "RuleStatus.FAIL", "RuleStatus.ERROR"}
)


def _is_failed_status(raw: Any) -> bool:
    return str(raw or "").upper().replace("RULESTATUS.", "") in {"FAIL", "ERROR", "FAILED"}


def _iso_ts(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(raw)


def _load_schedule(datasource: str, table_name: str, connection_id: str | None) -> dict[str, Any]:
    default = {
        "enabled": False,
        "frequency": "daily",
        "time": "00:00",
        "timezone": "UTC",
        "cron_expression": None,
    }
    try:
        from app.services.platform.store_factory import get_schedule_store

        rec = get_schedule_store().get_schedule(datasource, table_name, connection_id=connection_id)
        if not rec:
            return default
        return {
            "enabled": bool(rec.get("enabled", False)),
            "frequency": rec.get("frequency") or "daily",
            "time": rec.get("time") or "00:00",
            "timezone": rec.get("timezone") or "UTC",
            "cron_expression": rec.get("cron_expression"),
            "day_of_week": rec.get("day_of_week"),
            "updated_at": rec.get("updated_at"),
        }
    except Exception as exc:
        logger.warning("[execution_details] schedule read failed table=%s: %s", table_name, exc)
        return default


def _failure_trend_from_runs(runs: list[dict[str, Any]], *, days: int = 14) -> list[dict[str, Any]]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, days))).date()
    by_day: dict[str, int] = {}
    for run in runs:
        ts_raw = run.get("execution_ts") or run.get("ts")
        failed = int(run.get("failed_rules") or run.get("failed") or 0)
        if failed <= 0:
            continue
        try:
            if isinstance(ts_raw, datetime):
                day = ts_raw.date().isoformat()
            else:
                day = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00")).date().isoformat()
        except Exception:
            continue
        if datetime.fromisoformat(day).date() < cutoff:
            continue
        by_day[day] = by_day.get(day, 0) + failed
    return [{"date": d, "failed_count": by_day[d]} for d in sorted(by_day.keys())]


def _empty_execution_payload(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    ds = (datasource or "databricks").strip().lower()
    return {
        "datasource": ds,
        "table_name": table_name,
        "connection_id": connection_id,
        "last_execution": None,
        "dq_score": None,
        "failed_rules": [],
        "failed_rules_count": 0,
        "schedule": _load_schedule(ds, table_name, connection_id),
        "run_duration_ms": None,
        "failure_trend": [],
        "execution_events_count": 0,
    }


def compute_table_execution_details_live(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    """Live Delta/results read — used only for snapshot materialization or explicit bypass."""
    return _compute_table_execution_details_live(
        datasource=datasource,
        table_name=table_name,
        connection_id=connection_id,
    )


def resolve_table_execution_details(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    bypass_snapshot: bool = False,
) -> dict[str, Any]:
    """
    Snapshot-first execution tab: reads ``execution_details`` from drilldown_snapshots when fresh.
    """
    from app.core.config import get_settings
    from app.core.container import get_snapshot_repository

    ds = (datasource or "databricks").strip().lower()
    settings = get_settings()

    if not bypass_snapshot and connection_id:
        try:
            snapshots = get_snapshot_repository()
            snap = snapshots.read_drilldown_snapshot(ds, connection_id, table_name)
            if snap:
                inner = snap.get("payload") if isinstance(snap.get("payload"), dict) else snap
                exec_details = (inner or {}).get("execution_details")
                if isinstance(exec_details, dict):
                    ttl = snapshots.default_drilldown_ttl_sec
                    fresh = snapshots.is_drilldown_snapshot_fresh(snap, ttl_sec=ttl)
                    out = dict(exec_details)
                    out["_meta"] = {
                        "read_mode": "snapshot",
                        "freshness_status": "fresh" if fresh else "stale",
                        "cache_hit": True,
                        "ttl_seconds": ttl,
                    }
                    return out
        except Exception as exc:
            logger.debug("[execution_details] snapshot read failed: %s", exc)

    if not settings.allow_drilldown_live_compute:
        out = _empty_execution_payload(datasource=ds, table_name=table_name, connection_id=connection_id)
        out["_meta"] = {
            "read_mode": "deferred",
            "freshness_status": "missing",
            "cache_hit": False,
        }
        return out

    live = _compute_table_execution_details_live(
        datasource=ds,
        table_name=table_name,
        connection_id=connection_id,
    )
    live["_meta"] = {"read_mode": "live", "freshness_status": "fresh", "cache_hit": False}
    return live


def _compute_table_execution_details_live(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
) -> dict[str, Any]:
    """
    Build execution-details payload from results.table_runs, rule_results,
    execution_events, and config.schedules.
    """
    from app.core.config import get_settings

    ds = (datasource or "databricks").strip().lower()
    schedule = _load_schedule(ds, table_name, connection_id)

    if not connection_id:
        return _empty_execution_payload(datasource=ds, table_name=table_name, connection_id=connection_id)

    platform = (get_settings().platform or "").lower()
    last_run: dict[str, Any] | None = None
    failed_rules: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    events_count = 0

    try:
        if platform == "databricks":
            from app.providers.databricks.results_repository import DatabricksResultsRepository

            repo = DatabricksResultsRepository.for_connection(connection_id, ds, table_name=table_name)
            stats = repo.get_latest_table_stats(ds, table_name)
            runs = repo.read_table_runs_last_n_days(ds, table_name, days=30)
            if runs:
                latest = runs[0]
                exec_id = str(latest.get("execution_id") or latest.get("run_id") or "")
                last_run = {
                    "execution_id": exec_id,
                    "execution_ts": _iso_ts(latest.get("execution_ts") or latest.get("ts")),
                    "status": latest.get("execution_status") or stats.get("last_run_status") or "UNKNOWN",
                    "total_rules": int(latest.get("total_rules") or stats.get("total_rules") or 0),
                    "passed_rules": int(latest.get("passed_rules") or stats.get("passed") or 0),
                    "failed_rules": int(latest.get("failed_rules") or stats.get("failed") or 0),
                }
                if exec_id:
                    for row in repo.read_rule_results_for_execution(exec_id):
                        if _is_failed_status(row.get("status")):
                            failed_rules.append(
                                {
                                    "rule_id": row.get("rule_id"),
                                    "status": row.get("status"),
                                    "expectation": row.get("expectation"),
                                    "column": row.get("column"),
                                    "execution_ts": _iso_ts(row.get("execution_ts")),
                                }
                            )
                try:
                    hist = repo.fetch_table_execution_history(table_name, limit=50)
                    events_count = len(hist or [])
                except Exception:
                    events_count = 0
            elif stats.get("last_run"):
                last_run = {
                    "execution_id": stats.get("execution_id"),
                    "execution_ts": _iso_ts(stats.get("last_run")),
                    "status": "UNKNOWN",
                    "total_rules": int(stats.get("total_rules") or 0),
                    "passed_rules": int(stats.get("passed") or 0),
                    "failed_rules": int(stats.get("failed") or 0),
                }
        else:
            from app.services.results_store import get_latest_table_stats, get_table_history

            stats = get_latest_table_stats(ds, table_name, connection_id=connection_id)
            runs = get_table_history(ds, table_name, days=30, connection_id=connection_id)
            if stats.get("last_run"):
                last_run = {
                    "execution_id": stats.get("execution_id"),
                    "execution_ts": _iso_ts(stats.get("last_run")),
                    "status": "FAILED" if int(stats.get("failed") or 0) > 0 else "SUCCESS",
                    "total_rules": int(stats.get("total_rules") or 0),
                    "passed_rules": int(stats.get("passed") or 0),
                    "failed_rules": int(stats.get("failed") or 0),
                }
    except Exception as exc:
        logger.warning("[execution_details] load failed table=%s: %s", table_name, exc)

    duration_ms = None
    dq_score = None
    if runs:
        top = runs[0]
        duration_ms = top.get("execution_duration_ms")
        if duration_ms is None and top.get("started_at") and top.get("completed_at"):
            try:
                start = top["started_at"]
                end = top["completed_at"]
                if not isinstance(start, datetime):
                    start = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
                if not isinstance(end, datetime):
                    end = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
                duration_ms = max(0.0, (end - start).total_seconds() * 1000.0)
            except Exception:
                duration_ms = None
        dq_score = top.get("dq_score")

    trend_source = runs if runs else []
    return {
        "datasource": ds,
        "table_name": table_name,
        "connection_id": connection_id,
        "last_execution": last_run,
        "dq_score": dq_score,
        "failed_rules": failed_rules,
        "failed_rules_count": len(failed_rules) if failed_rules else int((last_run or {}).get("failed_rules") or 0),
        "schedule": schedule,
        "run_duration_ms": duration_ms,
        "failure_trend": _failure_trend_from_runs(trend_source, days=14),
        "execution_events_count": events_count,
    }
