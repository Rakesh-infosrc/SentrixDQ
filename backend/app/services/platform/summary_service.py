from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings
from app.services.platform.store_factory import get_config_store, get_summary_store

logger = logging.getLogger(__name__)


def _is_databricks_platform() -> bool:
    return (get_settings().platform or "").lower() == "databricks"


def _rebuild_from_databricks(connection_id: str, env: str) -> dict[str, Any]:
    from app.providers.databricks.results_repository import (
        DatabricksResultsRepository,
        backfill_table_runs_for_connection,
    )

    backfill_stats = backfill_table_runs_for_connection(connection_id, days=90, limit=500)
    logger.info(
        "[DQ_PERSIST] rebuild backfill table_runs connection_id=%s inserted=%s",
        connection_id,
        backfill_stats.get("inserted"),
    )

    config_store = get_config_store()
    summary_store = get_summary_store()
    configs = config_store.list_tables_by_connection(env, connection_id)
    results: dict[str, Any] = {
        "total_configs": len(configs),
        "summaries_created": 0,
        "summaries_updated": 0,
        "failed": 0,
        "tables": [],
        "platform": "databricks",
        "table_runs_backfill": backfill_stats,
    }

    for cfg in configs:
        ds = str(cfg.get("datasource") or "")
        tn = str(cfg.get("table_name") or "")
        if not ds or not tn:
            continue
        try:
            repo = DatabricksResultsRepository.for_connection(connection_id, ds, table_name=tn)
            runs = repo.read_table_runs_last_n_days(ds, tn, days=30)
            if not runs:
                results["tables"].append({"table": tn, "status": "NO_RUNS_FOUND"})
                continue
            latest = runs[0]
            exec_id = str(latest.get("execution_id") or latest.get("run_id") or "")
            ts_raw = latest.get("execution_ts") or latest.get("ts")
            if isinstance(ts_raw, datetime):
                ts = ts_raw if ts_raw.tzinfo else ts_raw.replace(tzinfo=timezone.utc)
            else:
                ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)

            rule_rows = repo.read_rule_results_for_execution(exec_id) if exec_id else []
            fail_count = sum(
                1
                for row in rule_rows
                if str(row.get("status") or "").upper() in {"FAIL", "ERROR", "RULESTATUS.FAIL", "RULESTATUS.ERROR"}
            )
            window_stats = repo.get_table_failure_window_stats(datasource=ds, table_name=tn)
            iso_ts = ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            summary_store.upsert_latest_summary(
                env=env,
                datasource=ds,
                table_name=tn,
                latest_execution_id=exec_id,
                latest_ts=iso_ts,
                latest_dq_score=float(latest.get("dq_score") or 0),
                fail_count_24h=int(fail_count),
                last_failure_at=window_stats.get("last_failure_at")
                or (iso_ts if fail_count > 0 else None),
                fail_count_24h_window=window_stats.get("fail_count_24h_window"),
                fail_count_7d=window_stats.get("fail_count_7d"),
                fail_count_30d=window_stats.get("fail_count_30d"),
                anomaly_open_count=0,
                connection_id=connection_id,
            )
            results["summaries_updated"] += 1
            results["tables"].append({"table": tn, "status": "SYNCHRONIZED", "exec_id": exec_id})
        except Exception as exc:
            logger.error("Failed to rebuild Databricks summary for %s:%s: %s", ds, tn, exc)
            results["failed"] += 1

    try:
        from app.services.dashboard.governance_serving import governance_cache_clear

        governance_cache_clear()
    except Exception:
        pass

    return results


def rebuild_table_summaries(connection_id: str) -> dict[str, Any]:
    """
    Scans table_configs and cross-references with the latest execution results
    to populate/repair the table_summaries store (Delta on Databricks, SQLite locally).
    """
    settings = get_settings()
    env = settings.environment.value

    if _is_databricks_platform():
        return _rebuild_from_databricks(connection_id, env)

    from app.services.results_store import get_engine
    from sqlalchemy import text

    config_store = get_config_store()
    summary_store = get_summary_store()
    engine = get_engine()

    logger.info("Rebuilding table summaries for connection: %s", connection_id)

    configs = config_store.list_tables_by_connection(env, connection_id)
    logger.info("Found %s table configs for connection %s", len(configs), connection_id)

    results: dict[str, Any] = {
        "total_configs": len(configs),
        "summaries_created": 0,
        "summaries_updated": 0,
        "failed": 0,
        "tables": [],
    }

    for cfg in configs:
        ds = cfg.get("datasource")
        tn = cfg.get("table_name")
        if not ds or not tn:
            continue

        try:
            with engine.connect() as conn:
                stmt = text(
                    """
                    SELECT execution_id, ts, dq_score
                    FROM dq_table_runs
                    WHERE datasource = :ds AND table_name = :tn
                    ORDER BY ts DESC LIMIT 1
                    """
                )
                run = conn.execute(stmt, {"ds": ds, "tn": tn}).mappings().first()

                if run:
                    exec_id = str(run["execution_id"])
                    ts = run["ts"]
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)

                    f_stmt = text(
                        """
                        SELECT COUNT(*)
                        FROM dq_rule_results
                        WHERE execution_id = :eid AND status IN ('FAIL', 'ERROR', 'RuleStatus.FAIL', 'RuleStatus.ERROR')
                        """
                    )
                    fail_count = conn.execute(f_stmt, {"eid": exec_id}).scalar() or 0

                    summary_store.upsert_latest_summary(
                        env=env,
                        datasource=ds,
                        table_name=tn,
                        latest_execution_id=exec_id,
                        latest_ts=ts.isoformat(),
                        latest_dq_score=float(run["dq_score"] or 0),
                        fail_count_24h=int(fail_count),
                        last_failure_at=ts.isoformat() if int(fail_count) > 0 else None,
                        anomaly_open_count=0,
                        connection_id=connection_id,
                    )
                    results["summaries_updated"] += 1
                    results["tables"].append({"table": tn, "status": "SYNCHRONIZED", "exec_id": exec_id})
                else:
                    results["tables"].append({"table": tn, "status": "NO_RUNS_FOUND"})

        except Exception as exc:
            logger.error("Failed to rebuild summary for %s:%s: %s", ds, tn, exc)
            results["failed"] += 1

    return results
