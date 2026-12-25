from __future__ import annotations

import logging
import asyncio
from datetime import datetime, timezone
from typing import Any

from app.domain.schemas import ExecutionRequest
from app.services.platform.store_factory import get_results_store, get_summary_store
from app.services.results_store import get_table_history, get_score_history
from app.services.platform.application_service import application_service
from app.core.config import get_settings

logger = logging.getLogger(__name__)

async def refresh_dashboard_summary(
    env: str,
    ds: str,
    tn: str,
    results: Any,
    connection_id: str | None = None,
) -> None:
    """Refreshes trend and summary for the dashboard command center."""
    exec_id = str(getattr(results, "execution_id", ""))
    logger.info(
        "[DQ_PERSIST] table_summaries refresh start execution_id=%s table_name=%s connection_id=%s",
        exec_id,
        tn,
        connection_id,
    )

    try:
        # 1. Historical Trend (last 7 days)
        trend_7d = []
        try:
            history = []
            try:
                history = get_results_store().read_last_n_days(
                    env, ds, tn, days=7, connection_id=connection_id
                )
            except TypeError:
                history = get_results_store().read_last_n_days(env, ds, tn, days=7)
            except Exception:
                history = []
            
            if not history:
                if (get_settings().platform or "").lower() != "databricks":
                    history = get_table_history(ds, tn, days=7, connection_id=connection_id)
                else:
                    score_rows = get_score_history(ds, tn, days=7, connection_id=connection_id)
                    history = [
                        {
                            "execution_ts": r.get("execution_ts"),
                            "dq_score": r.get("dq_score"),
                        }
                        for r in score_rows
                    ]

            by_day: dict[str, float] = {}
            for r in history:
                ts_raw = r.get("execution_ts") or r.get("ts")
                if not ts_raw: continue
                if isinstance(ts_raw, datetime):
                    ts_dt = ts_raw
                else:
                    try:
                        ts_dt = datetime.fromisoformat(str(ts_raw))
                    except Exception: continue
                if ts_dt.tzinfo is None: ts_dt = ts_dt.replace(tzinfo=timezone.utc)
                day = ts_dt.date().isoformat()
                if day not in by_day: by_day[day] = float(r.get("dq_score") or 0.0)
            trend_7d = [{"date": d, "dq_score": by_day[d]} for d in sorted(by_day.keys())]
        except Exception as e:
            logger.warning(f" [DASHBOARD SYNC] Trend calculation failed for {tn}: {e}")

        # 2. Latest Stats
        fail_count_current_run = sum(1 for rr in results.rule_results if rr.status in ["FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR"])
        window_stats: dict[str, Any] = {}
        if connection_id and (get_settings().platform or "").lower() == "databricks":
            try:
                from app.providers.databricks.results_repository import DatabricksResultsRepository

                repo = DatabricksResultsRepository.for_connection(connection_id, ds, table_name=tn)
                window_stats = repo.get_table_failure_window_stats(datasource=ds, table_name=tn)
            except Exception as window_err:
                logger.warning("[DASHBOARD SYNC] window failure stats failed for %s: %s", tn, window_err)
        
        # 3. Persist to Global Summary Store (Firestore)
        try:
            latest_ts = results.execution_ts
            if latest_ts.tzinfo is None: latest_ts = latest_ts.replace(tzinfo=timezone.utc)

            iso_ts = latest_ts.astimezone(timezone.utc).isoformat()
            last_failure_at = window_stats.get("last_failure_at") or (
                iso_ts if int(fail_count_current_run) > 0 else None
            )
            get_summary_store().upsert_latest_summary(
                env=env,
                datasource=ds,
                table_name=tn,
                latest_execution_id=exec_id,
                latest_ts=iso_ts,
                latest_dq_score=float(results.dq_score),
                fail_count_24h=int(fail_count_current_run),
                last_failure_at=last_failure_at,
                fail_count_24h_window=window_stats.get("fail_count_24h_window"),
                fail_count_7d=window_stats.get("fail_count_7d"),
                fail_count_30d=window_stats.get("fail_count_30d"),
                anomaly_open_count=0, # Default if not computed
                trend_7d=trend_7d,
                connection_id=connection_id,
            )
            logger.info(
                "[DQ_PERSIST] table_summaries refresh success execution_id=%s table_name=%s connection_id=%s fail_count_24h=%s dq_score=%s",
                exec_id,
                tn,
                connection_id,
                int(fail_count_current_run),
                float(results.dq_score),
            )

            try:
                from app.services.dashboard.governance_serving import governance_cache_clear

                governance_cache_clear()
            except Exception:
                pass

            if int(fail_count_current_run) > 0 and connection_id:
                try:
                    from app.services.dashboard.drilldown_refresh_schedule import (
                        schedule_drilldown_snapshot_refresh,
                    )

                    schedule_drilldown_snapshot_refresh(
                        datasource=ds,
                        table_name=tn,
                        connection_id=connection_id,
                        refresh_reason="dq_failure_sync",
                        skip_coalesce=True,
                    )
                except Exception as warm_err:
                    logger.warning(
                        " [DASHBOARD SYNC] drilldown refresh schedule failed for %s: %s",
                        tn,
                        warm_err,
                    )
            
            # 4. Trigger Application Health Recomputation (Connection-aware) — non-blocking
            try:
                import asyncio

                asyncio.create_task(
                    application_service.update_all_apps_for_table(ds, tn, connection_id=connection_id)
                )
            except Exception as app_err:
                logger.warning(" [DASHBOARD SYNC] Application health schedule failed for %s: %s", tn, app_err)
            logger.info(f" [DASHBOARD SYNC] Application health recompute scheduled for {tn}")

        except Exception as e:
            logger.error(
                "[DQ_PERSIST] table_summaries refresh FAILED execution_id=%s table_name=%s connection_id=%s: %s",
                exec_id,
                tn,
                connection_id,
                e,
            )
            
    except Exception as e:
        logger.error(f" [DASHBOARD SYNC] Fatal error in sync: {e}")
