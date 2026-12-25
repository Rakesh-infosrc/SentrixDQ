"""Background post-run tasks after DQ table execution."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings
from app.core.container import get_app_repository
from app.domain.schemas import ExecutionRequest, TableRunResult
from app.services.alert_engine import alert_engine
from app.services.anomaly_detector import recompute_anomalies_for_table
from app.services.platform.store_factory import get_anomaly_store, get_results_store, get_summary_store
from app.services.results_store import persist_run

logger = logging.getLogger(__name__)


def _upsert_summary_from_run(
    *,
    env: str,
    ds: str,
    tn: str,
    result: TableRunResult,
    connection_id: str | None,
) -> None:
    """Legacy inline summary upsert (non-Databricks or when dashboard sync is unavailable)."""
    history = get_results_store().read_last_n_days(env, ds, tn, days=7, connection_id=connection_id)
    by_day: dict[str, float] = {}
    for r in history:
        ts_raw = r.get("execution_ts") or r.get("ts")
        if not isinstance(ts_raw, str):
            continue
        try:
            ts_dt = datetime.fromisoformat(ts_raw)
        except Exception:
            continue
        if ts_dt.tzinfo is None:
            ts_dt = ts_dt.replace(tzinfo=timezone.utc)
        day = ts_dt.date().isoformat()
        if day not in by_day:
            by_day[day] = float(r.get("dq_score") or 0.0)
    trend_7d = [{"date": d, "dq_score": by_day[d]} for d in sorted(by_day.keys())]

    fail_count_24h = sum(1 for rr in result.rule_results if str(rr.status) in ("FAIL", "ERROR"))
    anomalies = get_anomaly_store().list_anomalies(env, ds, tn, days=7)
    anomaly_open_count = sum(1 for a in anomalies if a.get("status") == "open")

    latest_ts = result.execution_ts
    if latest_ts.tzinfo is None:
        latest_ts = latest_ts.replace(tzinfo=timezone.utc)
    iso_ts = latest_ts.astimezone(timezone.utc).isoformat()
    get_summary_store().upsert_latest_summary(
        env=env,
        datasource=ds,
        table_name=tn,
        latest_execution_id=str(result.execution_id),
        latest_ts=iso_ts,
        latest_dq_score=float(result.dq_score),
        fail_count_24h=int(fail_count_24h),
        last_failure_at=iso_ts if int(fail_count_24h) > 0 else None,
        anomaly_open_count=int(anomaly_open_count),
        trend_7d=trend_7d,
        connection_id=connection_id,
    )


def run_post_table_execution_tasks_sync(
    req: ExecutionRequest,
    result: TableRunResult,
    *,
    include_persist: bool = True,
    include_dashboard: bool = True,
    include_alerts: bool = True,
    include_bq_sink: bool = False,
    include_s3_artifacts: bool = True,
    include_legacy_summary: bool = True,
    include_anomaly_recompute: bool = True,
) -> None:
    """
    Best-effort post-run work: table_runs persist, alerts, BQ sink, dashboard refresh,
    S3 artifacts, legacy summary, anomaly recompute.

    Rule-level results and config metadata are persisted inside run_table_checks.
    """
    settings = get_settings()
    env = settings.environment.value
    ds = req.datasource.value
    tn = req.table_name
    connection_id = getattr(req, "connection_id", None)

    if include_persist:
        try:
            persist_run(req, result)
        except Exception as exc:
            logger.warning("[POST_RUN] persist_run failed for %s: %s", tn, exc)

    if include_alerts:
        try:
            alert_engine.process_run_results(req, result)
        except Exception as exc:
            logger.error("[POST_RUN] Alert engine failed for %s: %s", tn, exc)

    if include_bq_sink:
        logger.debug("[POST_RUN] BigQuery sink disabled (Databricks-only deployment)")

    if include_s3_artifacts and settings.enable_s3_history:
        try:
            if getattr(result, "datasource", None) is None:
                result.datasource = ds  # type: ignore[attr-defined]
            get_results_store().write_table_run(result)
            get_results_store().write_rule_results(
                str(result.execution_id),
                result.rule_results,
                env=env,
                datasource=ds,
                table_name=tn,
                execution_ts=result.execution_ts,
            )
        except Exception:
            logger.warning("[POST_RUN] S3 execution artifacts failed for %s", tn, exc_info=False)

    if include_dashboard and (settings.platform or "").lower() == "databricks":
        try:
            import asyncio
            import time

            from app.services.dashboard_sync_service import refresh_dashboard_summary
            from app.services.execution.run_metrics import get_metrics_collector

            t0 = time.perf_counter()
            asyncio.run(
                refresh_dashboard_summary(env, ds, tn, result, connection_id=connection_id)
            )
            dash_ms = (time.perf_counter() - t0) * 1000.0
            collector = get_metrics_collector()
            if collector is not None:
                collector.set_dashboard_refresh_ms(dash_ms)
            logger.info("[POST_RUN] dashboard_refresh_ms=%.1f table=%s", dash_ms, tn)
        except Exception as exc:
            logger.warning("[POST_RUN] dashboard refresh failed for %s: %s", tn, exc)
    elif include_legacy_summary and include_dashboard:
        try:
            _upsert_summary_from_run(
                env=env, ds=ds, tn=tn, result=result, connection_id=connection_id
            )
        except Exception:
            logger.warning("[POST_RUN] legacy summary upsert failed for %s", tn, exc_info=False)

    if include_anomaly_recompute and settings.enable_anomaly_detection and settings.enable_s3_history:
        try:
            recompute_anomalies_for_table(ds, tn, days=7)
            anomalies = get_anomaly_store().list_anomalies(env, ds, tn, days=7)
            anomaly_open_count = sum(1 for a in anomalies if a.get("status") == "open")
            latest_ts = result.execution_ts
            if latest_ts.tzinfo is None:
                latest_ts = latest_ts.replace(tzinfo=timezone.utc)
            iso_ts = latest_ts.astimezone(timezone.utc).isoformat()
            fail_n = int(sum(1 for rr in result.rule_results if str(rr.status) in ("FAIL", "ERROR")))
            history = get_results_store().read_last_n_days(env, ds, tn, days=7)
            by_day: dict[str, float] = {}
            for r in history:
                ts_raw = r.get("execution_ts") or r.get("ts")
                if not isinstance(ts_raw, str):
                    continue
                try:
                    ts_dt = datetime.fromisoformat(ts_raw)
                except Exception:
                    continue
                if ts_dt.tzinfo is None:
                    ts_dt = ts_dt.replace(tzinfo=timezone.utc)
                day = ts_dt.date().isoformat()
                if day not in by_day:
                    by_day[day] = float(r.get("dq_score") or 0.0)
            trend_7d = [{"date": d, "dq_score": by_day[d]} for d in sorted(by_day.keys())]
            get_summary_store().upsert_latest_summary(
                env=env,
                datasource=ds,
                table_name=tn,
                latest_execution_id=str(result.execution_id),
                latest_ts=iso_ts,
                latest_dq_score=float(result.dq_score),
                fail_count_24h=fail_n,
                last_failure_at=iso_ts if fail_n > 0 else None,
                anomaly_open_count=int(anomaly_open_count),
                trend_7d=trend_7d,
                connection_id=connection_id,
            )
        except Exception:
            logger.warning("[POST_RUN] anomaly recompute failed for %s", tn, exc_info=False)


async def run_post_table_execution_tasks(
    req: ExecutionRequest,
    result: TableRunResult,
    **kwargs: Any,
) -> None:
    """Async wrapper for FastAPI background tasks."""
    from functools import partial
    import anyio

    await anyio.to_thread.run_sync(
        partial(run_post_table_execution_tasks_sync, req, result, **kwargs)
    )
