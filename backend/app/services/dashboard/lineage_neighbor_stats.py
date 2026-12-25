"""Bulk DQ stats for lineage upstream/downstream tables (materialize-time only)."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def bulk_neighbor_stats(table_ids: list[str]) -> dict[str, dict[str, Any]]:
    """
    Returns ``{table_id: {table_name, failed_count, total_count, last_run}}`` for each id.
    Intended for lineage snapshot materialization — not for GET request threads.
    """
    unique = list({str(t).strip() for t in table_ids if str(t).strip()})
    if not unique:
        return {}

    out: dict[str, dict[str, Any]] = {}
    try:
        from sqlalchemy import case, func, or_, select

        from app.services.results_store import dq_rule_results, dq_table_runs, get_engine, init_db

        init_db()
        engine = get_engine()
        with engine.connect() as db_conn:
            for tid in unique:
                clean_tid = tid.lower().replace("`", "").replace('"', "").strip()
                latest_run = db_conn.execute(
                    select(dq_table_runs.c.execution_id, dq_table_runs.c.ts)
                    .where(
                        or_(
                            func.lower(dq_table_runs.c.table_name) == clean_tid,
                            func.lower(dq_table_runs.c.table_name).like(f"%{clean_tid}"),
                            func.lower(clean_tid).like("%" + func.lower(dq_table_runs.c.table_name)),
                            func.replace(
                                func.replace(func.lower(dq_table_runs.c.table_name), "`", ""),
                                '"',
                                "",
                            ).like(f"%{clean_tid}"),
                        )
                    )
                    .order_by(dq_table_runs.c.ts.desc())
                    .limit(1)
                ).mappings().first()

                if not latest_run:
                    out[tid] = {
                        "table_name": tid,
                        "failed_count": 0,
                        "total_count": 0,
                        "last_run": None,
                    }
                    continue

                stats = db_conn.execute(
                    select(
                        func.sum(
                            case(
                                (
                                    dq_rule_results.c.status.in_(
                                        ["PASS", "RuleStatus.PASS", "ok"]
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("passed"),
                        func.sum(
                            case(
                                (
                                    dq_rule_results.c.status.in_(
                                        [
                                            "FAIL",
                                            "RuleStatus.FAIL",
                                            "ERROR",
                                            "RuleStatus.ERROR",
                                            "fail",
                                            "error",
                                            "alert",
                                        ]
                                    ),
                                    1,
                                ),
                                else_=0,
                            )
                        ).label("failed"),
                    ).where(dq_rule_results.c.execution_id == latest_run["execution_id"])
                ).mappings().first()

                passed = int(stats["passed"] or 0)
                failed = int(stats["failed"] or 0)
                ts = latest_run["ts"]
                out[tid] = {
                    "table_name": tid,
                    "failed_count": failed,
                    "total_count": passed + failed,
                    "last_run": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
                }
    except Exception as e:
        logger.warning("[lineage_neighbor_stats] bulk fetch failed: %s", e)
        for tid in unique:
            out.setdefault(
                tid,
                {"table_name": tid, "failed_count": 0, "total_count": 0, "last_run": None},
            )
    return out
