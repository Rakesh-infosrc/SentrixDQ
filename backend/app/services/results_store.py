from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    case,
    create_engine,
    delete,
    desc,
    func,
    insert,
    or_,
    select,
)

from app.domain.schemas import ExecutionRequest, TableRunResult


logger = logging.getLogger(__name__)

RESULTS_DB_PATH = Path(__file__).resolve().parents[2] / "data-sentinel.db"


def _is_databricks_platform() -> bool:
    from app.core.config import get_settings

    return (get_settings().platform or "").lower() == "databricks"


def _databricks_queries():
    from app.providers.databricks import results_repository

    return results_repository

_metadata = MetaData()

dq_table_runs = Table(
    "dq_table_runs",
    _metadata,
    Column("execution_id", String(64), primary_key=True),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("datasource", String(64), nullable=False, index=True),
    Column("table_name", String(512), nullable=False, index=True),
    Column("dq_score", Float, nullable=False),
    Column("connection_id", String(64), nullable=True, index=True),
    Column("metadata_json", Text, nullable=True),
)

dq_rule_results = Table(
    "dq_rule_results",
    _metadata,
    Column(
        "execution_id",
        String(64),
        ForeignKey("dq_table_runs.execution_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("rule_id", String(256), primary_key=True),
    Column("status", String(64), nullable=False, index=True),
    Column("expectation", String(256), nullable=True),
    Column("unexpected_count", Integer, nullable=True),
    Column("total_count", Integer, nullable=True),
    Column("downstream_impact_count", Integer, nullable=True, default=0),
    Column("details_json", Text, nullable=True),
)

dq_incidents = Table(
    "dq_incidents",
    _metadata,
    Column("incident_id", String(64), primary_key=True),
    Column("table_name", String(512), nullable=False, index=True),
    Column("datasource", String(64), nullable=False, index=True),
    Column("connection_id", String(64), nullable=True, index=True),
    Column("execution_id", String(64), nullable=True),
    Column("rule_id", String(256), nullable=True),
    Column("status", String(32), nullable=False, index=True),
    Column("assignee", String(256), nullable=True),
    Column("creator", String(256), nullable=True),
    Column("title", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("fix_explanation", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("resolved_at", DateTime(timezone=True), nullable=True),
)


job_store = None # Deferred import placeholder


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_engine():
    from app.core.config import Environment, get_settings

    settings = get_settings()

    if _is_databricks_platform() and settings.db_type == "local":
        if settings.environment in (Environment.PROD, Environment.STAGING) or not settings.enable_sqlite_rule_history_fallback:
            logger.info(
                "Databricks platform: using in-memory SQLite stub for legacy incident paths "
                "(production persists to Unity Catalog Delta)."
            )
            return create_engine(
                "sqlite:///:memory:",
                connect_args={"check_same_thread": False},
            )

    # Select DB URL based on toggle
    if settings.db_type == "cloud":
        db_url = settings.postgres_url or settings.database_url
        if not db_url:
            raise ValueError("Cloud DB type requested but no POSTGRES_URL or DATABASE_URL found in .env")
        
        # GCP Cloud SQL (Postgres) usually needs a pool size for performance
        if db_url.startswith("postgresql"):
            print("[DB] DATABASE CONNECTED: GCP Cloud SQL (PostgreSQL)")
            return create_engine(
                db_url,
                pool_size=10,
                max_overflow=20,
                pool_recycle=3600,
                pool_pre_ping=True,
                connect_args={
                    "connect_timeout": 30,
                    "keepalives": 1,
                    "keepalives_idle": 30,
                    "keepalives_interval": 10,
                    "keepalives_count": 5
                }
            )
        print(f"[URL] DATABASE CONNECTED: {db_url.split(':')[0]}")
        return create_engine(db_url)
    
    # Local SQLite Fallback
    print("[LOCAL] DATABASE CONNECTED: Local SQLite (data-sentinel.db)")
    RESULTS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{RESULTS_DB_PATH.as_posix()}",
        connect_args={"check_same_thread": False},
    )


_db_initialized = False

def init_db():
    global _db_initialized
    if _db_initialized:
        return
        
    engine = get_engine()
    
    # 1. Create tables if they don't exist
    _metadata.create_all(engine)
    
    # 2. Schema migration: Ensure essential columns and indices exist
    from sqlalchemy import text
    
    def _safe_execute(conn, stmt):
        try:
            with conn.begin_nested():
                conn.execute(text(stmt))
        except Exception:
            pass

    with engine.connect() as conn:
        is_postgres = engine.dialect.name == "postgresql"
        _safe_execute(conn, "ALTER TABLE dq_table_runs ADD COLUMN connection_id VARCHAR(64)")
        _safe_execute(conn, "ALTER TABLE dq_rule_results ADD COLUMN downstream_impact_count INTEGER DEFAULT 0")
        _safe_execute(conn, "ALTER TABLE dq_rule_results ADD COLUMN expectation VARCHAR(256)")

        if is_postgres:
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_table_runs_ts ON dq_table_runs (ts DESC)")
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_table_runs_lookup ON dq_table_runs (datasource, table_name)")
        else:
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_table_runs_connection_id ON dq_table_runs(connection_id)")
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_table_runs_ts ON dq_table_runs(ts)")
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_table_runs_ds_table ON dq_table_runs(datasource, table_name)")
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_rule_results_status ON dq_rule_results(status)")
            _safe_execute(conn, "CREATE INDEX IF NOT EXISTS idx_dq_rule_results_exec_id ON dq_rule_results(execution_id)")

    _db_initialized = True
    print("[DB] DATABASE INITIALIZED SUCCESSFULLY")


def persist_run(execution_request: ExecutionRequest, result: TableRunResult) -> None:
    from app.core.config import get_settings

    exec_id = str(result.execution_id)
    table_name = execution_request.table_name
    connection_id = getattr(execution_request, "connection_id", None)

    if (get_settings().platform or "").lower() == "databricks":
        if getattr(result, "bulk_persist_completed", False):
            logger.info(
                "[DQ_PERSIST] persist_run skip table_runs (bulk already persisted) execution_id=%s table_name=%s",
                exec_id,
                table_name,
            )
            try:
                ds_val = (
                    execution_request.datasource.value
                    if hasattr(execution_request.datasource, "value")
                    else str(execution_request.datasource)
                )
                from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_after_persist

                invalidate_asset_drilldown_after_persist(
                    datasource=ds_val,
                    table_name=execution_request.table_name,
                    connection_id=getattr(execution_request, "connection_id", None),
                    execution_id=str(result.execution_id),
                )
            except Exception as e:
                logger.warning("asset drilldown snapshot invalidation failed (non-fatal): %s", e)
            return

        logger.info(
            "[DQ_PERSIST] persist_run start execution_id=%s table_name=%s connection_id=%s",
            exec_id,
            table_name,
            connection_id,
        )
        try:
            from app.services.platform.store_factory import get_results_store

            run_result = result
            cid = connection_id
            if cid and not run_result.connection_id:
                run_result = run_result.model_copy(update={"connection_id": cid})
            if not run_result.datasource:
                ds_val = (
                    execution_request.datasource.value
                    if hasattr(execution_request.datasource, "value")
                    else str(execution_request.datasource)
                )
                run_result = run_result.model_copy(update={"datasource": ds_val})
            get_results_store().write_table_run(run_result)
            logger.info(
                "[DQ_PERSIST] persist_run table_runs ok execution_id=%s table_name=%s connection_id=%s",
                exec_id,
                table_name,
                connection_id,
            )
        except Exception as exc:
            logger.error(
                "[DQ_PERSIST] persist_run table_runs FAILED execution_id=%s table_name=%s connection_id=%s: %s",
                exec_id,
                table_name,
                connection_id,
                exc,
            )
        try:
            ds_val = (
                execution_request.datasource.value
                if hasattr(execution_request.datasource, "value")
                else str(execution_request.datasource)
            )
            from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_after_persist

            invalidate_asset_drilldown_after_persist(
                datasource=ds_val,
                table_name=execution_request.table_name,
                connection_id=getattr(execution_request, "connection_id", None),
                execution_id=str(result.execution_id),
            )
        except Exception as e:
            logger.warning("asset drilldown snapshot invalidation failed (non-fatal): %s", e)
        return

    init_db()
    engine = get_engine()

    metadata_payload: dict[str, Any] = {
        "run_mode": getattr(execution_request.run_mode, "value", execution_request.run_mode),
        "date": execution_request.date.isoformat() if execution_request.date else None,
        "rules_subset": execution_request.rules_subset,
    }
    if getattr(result, "table_score", None) is not None:
        metadata_payload["table_score"] = result.table_score
    if getattr(result, "metric_scores", None):
        metadata_payload["metric_scores"] = result.metric_scores
    if getattr(result, "severity_scores", None):
        metadata_payload["severity_scores"] = result.severity_scores
    if getattr(result, "score_denominators", None):
        metadata_payload["score_denominators"] = result.score_denominators
    if getattr(result, "execution_performance", None) is not None:
        metadata_payload["execution_performance"] = result.execution_performance.model_dump()

    exec_id = str(result.execution_id)
    ts = result.execution_ts
    if ts.tzinfo is None:
        # store UTC
        ts = ts.replace(tzinfo=timezone.utc)

    with engine.begin() as conn:
        # Idempotency: if execution_id exists (unlikely), replace.
        conn.execute(delete(dq_rule_results).where(dq_rule_results.c.execution_id == exec_id))
        conn.execute(delete(dq_table_runs).where(dq_table_runs.c.execution_id == exec_id))

        conn.execute(
            insert(dq_table_runs).values(
                execution_id=exec_id,
                ts=ts,
                datasource=execution_request.datasource.value if hasattr(execution_request.datasource, "value") else str(execution_request.datasource),
                table_name=execution_request.table_name,
                dq_score=float(result.dq_score),
                connection_id=getattr(execution_request, "connection_id", None),
                metadata_json=json.dumps(metadata_payload, ensure_ascii=False),
            )
        )

        for rr in result.rule_results:
            details_blob: dict[str, Any] = dict(rr.details or {})
            if getattr(rr, "pass_ratio", None) is not None:
                details_blob["pass_ratio"] = rr.pass_ratio
            if getattr(rr, "rule_score", None) is not None:
                details_blob["rule_score"] = rr.rule_score
            if getattr(rr, "expected_value", None):
                details_blob["expected_value"] = rr.expected_value
            if getattr(rr, "actual_value", None):
                details_blob["actual_value"] = rr.actual_value
            conn.execute(
                insert(dq_rule_results).values(
                    execution_id=exec_id,
                    rule_id=rr.rule_id,
                    status=str(rr.status),
                    expectation=rr.expectation,
                    unexpected_count=rr.unexpected_count,
                    total_count=rr.total_count,
                    details_json=json.dumps(details_blob, ensure_ascii=False),
                )
            )

    try:
        ds_val = (
            execution_request.datasource.value
            if hasattr(execution_request.datasource, "value")
            else str(execution_request.datasource)
        )
        from app.services.dashboard.snapshot_invalidation import invalidate_asset_drilldown_after_persist

        invalidate_asset_drilldown_after_persist(
            datasource=ds_val,
            table_name=execution_request.table_name,
            connection_id=getattr(execution_request, "connection_id", None),
            execution_id=exec_id,
        )
    except Exception as e:
        logger.warning("asset drilldown snapshot invalidation failed (non-fatal): %s", e)


def _parse_json(text: str | None) -> dict[str, Any]:
    if not text:
        return {}
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_FAILED_RULE_STATUSES = ("FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR")


def is_failed_rule_status(status: Any) -> bool:
    """True for FAIL/ERROR variants stored in dq_rule_results.status."""
    s = str(status or "").strip().upper()
    if not s or "SKIP" in s:
        return False
    if s in ("PASS", "RULESTATUS.PASS"):
        return False
    return "FAIL" in s or "ERROR" in s


def _pick_drilldown_execution_id(history: list[dict[str, Any]], *, window_days: int = 7) -> str | None:
    """
    Choose the execution whose failed-rule rows should populate the Rules tab.

    Uses the newest run in the last ``window_days`` with the highest ``failed_count`` so a
    recent partial re-run (one rule) does not hide failures from the latest full scan.
    """
    if not history:
        return None
    cutoff = _utc_now() - timedelta(days=max(1, int(window_days)))
    recent: list[dict[str, Any]] = []
    for row in history:
        ts = row.get("ts")
        if ts is not None:
            if getattr(ts, "tzinfo", None) is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < cutoff:
                continue
        recent.append(row)
    if not recent:
        recent = list(history[:15])

    with_failures = [r for r in recent if int(r.get("failed_count") or 0) > 0]
    if not with_failures:
        return str(recent[0]["execution_id"])

    max_failed = max(int(r.get("failed_count") or 0) for r in with_failures)
    best = [r for r in with_failures if int(r.get("failed_count") or 0) == max_failed]
    return str(best[0]["execution_id"])


def _normalize_drilldown_rule_row(d: dict[str, Any]) -> dict[str, Any]:
    details = d.get("details") if isinstance(d.get("details"), dict) else {}
    if not d.get("severity") and details.get("severity"):
        d["severity"] = details.get("severity")
    if not details.get("column"):
        cols = details.get("columns")
        if isinstance(cols, list) and cols:
            details = {**details, "column": cols[0]}
            d["details"] = details
    return d


def _rule_execution_result_to_drilldown_dict(rec: Any) -> dict[str, Any]:
    details = dict(getattr(rec, "details_json", None) or {})
    if getattr(rec, "expected_value", None):
        details.setdefault("expected_value", rec.expected_value)
    if getattr(rec, "actual_value", None):
        details.setdefault("actual_value", rec.actual_value)
    ts = getattr(rec, "execution_ts", None)
    return _normalize_drilldown_rule_row(
        {
            "rule_id": rec.rule_id,
            "status": rec.status,
            "expectation": rec.expectation,
            "unexpected_count": rec.unexpected_count,
            "total_count": rec.total_count,
            "details": details,
            "execution_id": str(rec.execution_id),
            "last_run_ts": ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None),
        }
    )


def _fetch_per_rule_latest_failed_from_postgres(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    """Latest dq_rule_results row per rule_id where status is FAIL/ERROR (Cloud SQL path)."""
    init_db()
    engine = get_engine()
    tbl = table_name.lower()
    with engine.connect() as conn:
        stmt = (
            select(
                dq_rule_results.c.execution_id,
                dq_rule_results.c.rule_id,
                dq_rule_results.c.status,
                dq_rule_results.c.expectation,
                dq_rule_results.c.unexpected_count,
                dq_rule_results.c.total_count,
                dq_rule_results.c.details_json,
                dq_table_runs.c.ts,
            )
            .select_from(
                dq_rule_results.join(
                    dq_table_runs,
                    dq_rule_results.c.execution_id == dq_table_runs.c.execution_id,
                )
            )
            .where(func.lower(dq_table_runs.c.datasource) == datasource.lower())
            .where(
                or_(
                    func.lower(dq_table_runs.c.table_name) == tbl,
                    func.lower(dq_table_runs.c.table_name).like(f"%{tbl}"),
                )
            )
            .where(dq_rule_results.c.status.in_(_FAILED_RULE_STATUSES))
        )
        if connection_id:
            stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)

        rows = conn.execute(stmt.order_by(dq_table_runs.c.ts.desc())).mappings().all()

    latest_by_rule: dict[str, dict[str, Any]] = {}
    for r in rows:
        rid = str(r.get("rule_id") or "")
        if not rid or rid in latest_by_rule:
            continue
        d = dict(r)
        d["details"] = _parse_json(d.pop("details_json", None))
        ts = d.pop("ts", None)
        d["last_run_ts"] = ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None)
        latest_by_rule[rid] = _normalize_drilldown_rule_row(d)

    return [
        v
        for v in latest_by_rule.values()
        if is_failed_rule_status(v.get("status"))
    ]


def enrich_execution_summary_from_history(
    summaries: list[dict[str, Any]],
    seen_rule_ids: set[str],
    *,
    table_name: str,
    connection_id: str | None,
    config_rule_ids: set[str] | None = None,
    limit: int = 500,
) -> tuple[list[dict[str, Any]], set[str]]:
    """
    Fill execution-summary rows from execution timeline when rule_results is empty.
    """
    try:
        from app.services.history_store import fetch_table_history
    except Exception:
        return summaries, seen_rule_ids

    datasource = "databricks" if _is_databricks_platform() else None
    runs = fetch_table_history(
        table_name,
        connection_id=connection_id,
        limit=limit,
        datasource=datasource,
    )
    if not runs and connection_id and not _is_databricks_platform():
        runs = fetch_table_history(table_name, connection_id=None, limit=limit)

    for run in runs:
        rid = str(run.get("rule_id") or "")
        if not rid or rid in seen_rule_ids:
            continue
        if config_rule_ids is not None and rid not in config_rule_ids:
            continue
        st = str(run.get("status") or "").lower()
        if st == "success":
            status = "PASS"
        elif st in ("failed", "fail"):
            status = "FAIL"
        elif st == "error":
            status = "ERROR"
        else:
            status = st.upper() or None

        start = run.get("start_time")
        ts_iso = start if isinstance(start, str) else (
            start.isoformat() if hasattr(start, "isoformat") else None
        )

        seen_rule_ids.add(rid)
        summaries.append(
            {
                "rule_id": rid,
                "status": status,
                "execution_ts": ts_iso,
                "execution_id": str(run.get("run_id") or ""),
                "unexpected_count": run.get("rows_failed"),
                "details": {"explanation": run.get("explanation")},
                "explanation": run.get("explanation"),
                "message": run.get("error_message"),
            }
        )

    return summaries, seen_rule_ids


def _failed_rules_from_run_history(
    table_name: str,
    connection_id: str | None = None,
    *,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """
    Latest failed run per rule from execution timeline (History tab source).
    """
    try:
        from app.services.history_store import fetch_table_history
    except Exception:
        return []

    datasource = "databricks" if _is_databricks_platform() else None
    runs = fetch_table_history(
        table_name,
        connection_id=connection_id,
        limit=limit,
        datasource=datasource,
    )
    if not runs and connection_id and not _is_databricks_platform():
        runs = fetch_table_history(table_name, connection_id=None, limit=limit)

    latest_by_rule: dict[str, dict[str, Any]] = {}
    for run in runs:
        rid = str(run.get("rule_id") or "")
        if not rid or rid in latest_by_rule:
            continue
        st = str(run.get("status") or "").lower()
        if st not in ("failed", "fail", "error"):
            continue
        latest_by_rule[rid] = _normalize_drilldown_rule_row(
            {
                "rule_id": rid,
                "status": "FAIL",
                "expectation": run.get("expectation_type"),
                "unexpected_count": run.get("rows_failed"),
                "total_count": run.get("rows_checked"),
                "details": {"explanation": run.get("explanation")},
                "execution_id": run.get("run_id"),
                "last_run_ts": run.get("start_time"),
            }
        )
    return list(latest_by_rule.values())


def get_drilldown_failed_rules(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    *,
    history_days: int = 90,
    window_days: int = 90,
) -> list[dict[str, Any]]:
    """
    Failed rules for the governance asset Rules tab.

    Matches Tables/Rules: latest stored result **per rule_id** (not only one batch execution).
    """
    from app.services.results.rule_results_store import fetch_latest_table_results

    lookback_days = max(int(history_days), int(window_days))
    latest_recs = fetch_latest_table_results(
        datasource, table_name, connection_id=connection_id, days=lookback_days
    )
    if not latest_recs and connection_id:
        latest_recs = fetch_latest_table_results(datasource, table_name, connection_id=None, days=lookback_days)

    out: list[dict[str, Any]] = []
    for rec in latest_recs:
        if not is_failed_rule_status(getattr(rec, "status", None)):
            continue
        out.append(_rule_execution_result_to_drilldown_dict(rec))

    if out:
        return sorted(out, key=lambda x: str(x.get("rule_id") or ""))

    try:
        out = _fetch_per_rule_latest_failed_from_postgres(datasource, table_name, connection_id)
        if out:
            return sorted(out, key=lambda x: str(x.get("rule_id") or ""))
    except Exception as e:
        logger.warning("Postgres drilldown failed-rules lookup failed for %s: %s", table_name, e)

    out = _failed_rules_from_run_history(table_name, connection_id=connection_id)
    if out:
        return sorted(out, key=lambda x: str(x.get("rule_id") or ""))

    history = get_table_history(datasource, table_name, days=history_days, connection_id=connection_id)
    exec_id = _pick_drilldown_execution_id(history, window_days=window_days)
    if not exec_id:
        return []

    _, all_rules = get_run(exec_id)
    for r in all_rules:
        if not is_failed_rule_status(r.get("status")):
            continue
        d = dict(r)
        d["details"] = d.get("details") if isinstance(d.get("details"), dict) else _parse_json(
            d.pop("details_json", None) if "details_json" in d else None
        )
        out.append(_normalize_drilldown_rule_row(d))
    return sorted(out, key=lambda x: str(x.get("rule_id") or ""))


def get_run(execution_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if _is_databricks_platform():
        return _databricks_queries().find_run_across_connections(execution_id)

    init_db()
    engine = get_engine()
    with engine.connect() as conn:
        run_row = conn.execute(
            select(dq_table_runs).where(dq_table_runs.c.execution_id == execution_id)
        ).mappings().first()
        if not run_row:
            return None, []
        rule_rows = conn.execute(
            select(dq_rule_results).where(dq_rule_results.c.execution_id == execution_id)
        ).mappings().all()
        run = dict(run_row)
        run["metadata"] = _parse_json(run.pop("metadata_json", None))
        rules: list[dict[str, Any]] = []
        for r in rule_rows:
            d = dict(r)
            d["details"] = _parse_json(d.pop("details_json", None))
            rules.append(d)
        return run, rules


def get_table_history(datasource: str, table_name: str, days: int, connection_id: str | None = None) -> list[dict[str, Any]]:
    if _is_databricks_platform():
        return _databricks_queries().query_table_history(
            datasource, table_name, days, connection_id=connection_id
        )

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(days=max(0, int(days)))
    with engine.connect() as conn:
        stmt = (
            select(dq_table_runs)
            .where(func.lower(dq_table_runs.c.datasource) == datasource.lower())
            .where(or_(
                func.lower(dq_table_runs.c.table_name) == table_name.lower(),
                func.lower(dq_table_runs.c.table_name).like(f"%{table_name.lower()}")
            ))
            .where(dq_table_runs.c.ts >= cutoff)
        )
        
        if connection_id:
            stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
            
        rows = conn.execute(stmt.order_by(dq_table_runs.c.ts.desc())).mappings().all()
        
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["metadata"] = _parse_json(d.pop("metadata_json", None))
            
            # Subquery to get failed count for this run
            f_count = conn.execute(
                select(func.count())
                .select_from(dq_rule_results)
                .where(dq_rule_results.c.execution_id == d["execution_id"])
                .where(dq_rule_results.c.status.in_(["FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR"]))
            ).scalar()
            d["failed_count"] = int(f_count or 0)
            
            out.append(d)
        return out


def get_latest_failures(limit: int = 50, connection_id: str | list[str] | None = None) -> list[dict[str, Any]]:
    if _is_databricks_platform():
        return _databricks_queries().query_latest_failures(limit=limit, connection_id=connection_id)

    init_db()
    engine = get_engine()
    lim = max(1, min(int(limit), 500))
    with engine.connect() as conn:
        stmt = (
            select(
                dq_table_runs.c.execution_id,
                dq_table_runs.c.ts,
                dq_table_runs.c.datasource,
                dq_table_runs.c.table_name,
                dq_rule_results.c.rule_id,
                dq_rule_results.c.status,
                dq_rule_results.c.expectation,
                dq_rule_results.c.unexpected_count,
                dq_rule_results.c.total_count,
                dq_rule_results.c.details_json,
                dq_table_runs.c.connection_id,
            )
            .select_from(dq_rule_results.join(dq_table_runs, dq_rule_results.c.execution_id == dq_table_runs.c.execution_id))
            .where(dq_rule_results.c.status.in_(["RuleStatus.FAIL", "RuleStatus.ERROR", "FAIL", "ERROR"]))
        )
        
        if connection_id and connection_id != "all":
            if isinstance(connection_id, list):
                stmt = stmt.where(dq_table_runs.c.connection_id.in_(connection_id))
            else:
                stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
            
        stmt = stmt.order_by(dq_table_runs.c.ts.desc()).limit(lim)
        
        rows = conn.execute(stmt).mappings().all()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["details"] = _parse_json(d.pop("details_json", None))
            out.append(d)
        return out


def count_rule_failures(
    *, datasource: str, table_name: str, hours: int = 24, statuses: list[str] | None = None, connection_id: str | None = None
) -> int:
    if _is_databricks_platform():
        return _databricks_queries().query_count_rule_failures(
            datasource=datasource,
            table_name=table_name,
            hours=hours,
            connection_id=connection_id,
        )

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(hours=max(0, int(hours)))
    statuses = statuses or ["FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR"]

    stmt = (
        select(func.count())
        .select_from(dq_rule_results.join(dq_table_runs, dq_rule_results.c.execution_id == dq_table_runs.c.execution_id))
        .where(func.lower(dq_table_runs.c.datasource) == datasource.lower())
        .where(or_(
            func.lower(dq_table_runs.c.table_name) == table_name.lower(),
            func.lower(dq_table_runs.c.table_name).like(f"%{table_name.lower()}")
        ))
        .where(dq_table_runs.c.ts >= cutoff)
        .where(dq_rule_results.c.status.in_(statuses))
    )
    
    if connection_id:
        stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
        
    with engine.connect() as conn:
        n = conn.execute(stmt).scalar()
        return int(n or 0)


def purge_older_than(days: int = 7) -> int:
    """
    Delete table runs and their rule results older than `days`.
    Returns count of deleted table runs.
    """

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(days=max(0, int(days)))

    with engine.begin() as conn:
        # Find affected execution ids
        ids = conn.execute(
            select(dq_table_runs.c.execution_id).where(dq_table_runs.c.ts < cutoff)
        ).scalars().all()
        if not ids:
            return 0
        conn.execute(delete(dq_rule_results).where(dq_rule_results.c.execution_id.in_(ids)))
        res = conn.execute(delete(dq_table_runs).where(dq_table_runs.c.execution_id.in_(ids)))
        return int(res.rowcount or 0)


def delete_table_run_history(
    datasource: str | None = None,
    table_name: str | None = None,
    dry_run: bool = False,
) -> int:
    """
    Delete table run history from dq_results.db (dq_table_runs + dq_rule_results).
    Used by delete_run_history.py and delete_all_rules.py --include-history.
    - If both None: delete all runs.
    - If datasource only: delete all runs for that datasource.
    - If both: delete runs for that table only.
    Returns number of table runs deleted.
    """
    init_db()
    engine = get_engine()
    with engine.begin() as conn:
        stmt = select(dq_table_runs)
        if datasource is not None:
            stmt = stmt.where(dq_table_runs.c.datasource == datasource)
        if table_name is not None:
            stmt = stmt.where(dq_table_runs.c.table_name == table_name)
        rows = conn.execute(stmt).mappings().all()
        ids = [r["execution_id"] for r in rows]
        if not ids:
            return 0
        if dry_run:
            return len(ids)
        conn.execute(delete(dq_rule_results).where(dq_rule_results.c.execution_id.in_(ids)))
        conn.execute(delete(dq_table_runs).where(dq_table_runs.c.execution_id.in_(ids)))
        return len(ids)


def get_global_rule_trends(days: int = 7, connection_id: str | list[str] | None = None) -> list[dict[str, Any]]:
    """
    Returns daily pass/fail counts across all tables for the specified number of days.
    """
    if _is_databricks_platform():
        return _databricks_queries().query_global_rule_trends(days=days, connection_id=connection_id)

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(days=max(0, int(days)))

    with engine.connect() as conn:
        # Cross-compatible date grouping logic
        is_postgres = engine.dialect.name == "postgresql"
        date_func = func.to_char(dq_table_runs.c.ts, "YYYY-MM-DD") if is_postgres else func.strftime("%Y-%m-%d", dq_table_runs.c.ts)

        stmt = (
            select(
                date_func.label("date"),
                func.sum(case((dq_rule_results.c.status.in_(["RuleStatus.PASS", "PASS"]), 1), else_=0)).label("passed"),
                func.sum(case((dq_rule_results.c.status.in_(["RuleStatus.FAIL", "RuleStatus.ERROR", "FAIL", "ERROR"]), 1), else_=0)).label("failed")
            )
            .select_from(dq_rule_results.join(dq_table_runs, dq_rule_results.c.execution_id == dq_table_runs.c.execution_id))
            .where(dq_table_runs.c.ts >= cutoff)
        )
        
        if connection_id and connection_id != "all":
            if isinstance(connection_id, list):
                stmt = stmt.where(dq_table_runs.c.connection_id.in_(connection_id))
            else:
                stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
        
        stmt = stmt.group_by("date").order_by("date")
        
        results = conn.execute(stmt).mappings().all()
        data_by_date = {r["date"]: dict(r) for r in results}
        
        # PAD MISSING DATES to ensure a continuous graph
        out = []
        now_date = datetime.now(timezone.utc).date()
        for i in range(days + 1):
            d_str = (now_date - timedelta(days=days-i)).isoformat()
            if d_str in data_by_date:
                out.append({
                    "date": d_str,
                    "timestamp": d_str,
                    "passed": int(data_by_date[d_str]["passed"] or 0),
                    "failed": int(data_by_date[d_str]["failed"] or 0),
                    "fail_count": int(data_by_date[d_str]["failed"] or 0)
                })
            else:
                out.append({"date": d_str, "timestamp": d_str, "passed": 0, "failed": 0, "fail_count": 0})
        return out


def get_total_failures_window(days: int = 7, connection_id: str | list[str] | None = None) -> int:
    """
    Returns total rule failures across all monitored tables specifically for the last N days.
    """
    if _is_databricks_platform():
        return _databricks_queries().query_total_failures_window(days=days, connection_id=connection_id)

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(days=max(1, int(days)))
    
    with engine.connect() as conn:
        stmt = (
            select(func.count())
            .select_from(dq_rule_results.join(dq_table_runs, dq_rule_results.c.execution_id == dq_table_runs.c.execution_id))
            .where(dq_table_runs.c.ts >= cutoff)
            .where(dq_rule_results.c.status.in_(["RuleStatus.FAIL", "RuleStatus.ERROR", "FAIL", "ERROR"]))
        )
        
        if connection_id and connection_id != "all":
            if isinstance(connection_id, list):
                stmt = stmt.where(dq_table_runs.c.connection_id.in_(connection_id))
            else:
                stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
            
        n = conn.execute(stmt).scalar()
        return int(n or 0)


def list_failing_tables_latest_run_in_window(
    *,
    hours: int = 24,
    connection_id: str | list[str] | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """
    Tables whose *latest DQ run within the window* has at least one failed rule.
    """
    if _is_databricks_platform():
        return _databricks_queries().query_failing_tables_latest_run_in_window(
            hours=hours, connection_id=connection_id, limit=limit
        )

    init_db()
    engine = get_engine()
    cutoff = _utc_now() - timedelta(hours=max(1, int(hours)))
    lim = max(1, min(int(limit), 500))

    latest_subq = (
        select(
            dq_table_runs.c.datasource,
            dq_table_runs.c.table_name,
            dq_table_runs.c.connection_id,
            func.max(dq_table_runs.c.ts).label("max_ts"),
        )
        .where(dq_table_runs.c.ts >= cutoff)
        .group_by(
            dq_table_runs.c.datasource,
            dq_table_runs.c.table_name,
            dq_table_runs.c.connection_id,
        )
    )
    if connection_id and connection_id != "all":
        if isinstance(connection_id, list):
            latest_subq = latest_subq.where(dq_table_runs.c.connection_id.in_(connection_id))
        else:
            latest_subq = latest_subq.where(dq_table_runs.c.connection_id == connection_id)
    latest = latest_subq.subquery()

    rules_failed = func.sum(
        case((dq_rule_results.c.status.in_(_FAILED_RULE_STATUSES), 1), else_=0)
    ).label("rules_failed")
    rules_total = func.count(dq_rule_results.c.rule_id).label("rules_total")

    conn_match = func.coalesce(dq_table_runs.c.connection_id, "") == func.coalesce(
        latest.c.connection_id, ""
    )

    stmt = (
        select(
            dq_table_runs.c.execution_id,
            dq_table_runs.c.ts,
            dq_table_runs.c.datasource,
            dq_table_runs.c.table_name,
            dq_table_runs.c.connection_id,
            dq_table_runs.c.dq_score,
            rules_failed,
            rules_total,
        )
        .select_from(
            dq_table_runs.join(
                latest,
                and_(
                    func.lower(dq_table_runs.c.datasource) == func.lower(latest.c.datasource),
                    dq_table_runs.c.table_name == latest.c.table_name,
                    conn_match,
                    dq_table_runs.c.ts == latest.c.max_ts,
                ),
            ).join(
                dq_rule_results,
                dq_rule_results.c.execution_id == dq_table_runs.c.execution_id,
            )
        )
        .group_by(
            dq_table_runs.c.execution_id,
            dq_table_runs.c.ts,
            dq_table_runs.c.datasource,
            dq_table_runs.c.table_name,
            dq_table_runs.c.connection_id,
            dq_table_runs.c.dq_score,
        )
        .having(rules_failed > 0)
        .order_by(desc(rules_failed), desc(dq_table_runs.c.ts))
        .limit(lim)
    )

    with engine.connect() as conn:
        rows = conn.execute(stmt).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        ts = d.get("ts")
        ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None)
        failed = int(d.get("rules_failed") or 0)
        total = int(d.get("rules_total") or 0)
        out.append(
            {
                "datasource": str(d.get("datasource") or "").lower(),
                "table_name": d.get("table_name"),
                "connection_id": d.get("connection_id"),
                "latest_execution_id": d.get("execution_id"),
                "latest_ts": ts_iso,
                "last_failure_at": ts_iso if failed > 0 else None,
                "fail_count_24h": failed,
                "rules_failed": failed,
                "rules_total": total,
                "latest_dq_score": d.get("dq_score"),
                "failure_rate": round(failed / max(1, total), 4) if total else None,
            }
        )
    return out


def get_score_history(
    datasource: str,
    table_name: str,
    days: int = 30,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    if _is_databricks_platform():
        return _databricks_queries().query_score_history(
            datasource, table_name, days=days, connection_id=connection_id
        )
    return []


def get_active_rules_count(connection_id: str | None = None) -> int:
    """
    Calculates total active rules by summing unique rules from the latest summary snapshots.
    Note: For a truly global view of ALL configured rules (even if not run), 
    we normally query the ConfigStore. This method uses the historical run data.
    """
    # This falls back to ConfigStore count if we want 'Configured Rules' vs 'Executed Rules'.
    # For now, let's just make it return a placeholder or use count from results if needed.
    return 0 


def get_latest_table_stats(datasource: str, table_name: str, connection_id: str | None = None) -> dict[str, Any]:
    """
    Returns rule execution statistics (passed, failed, skipped) for the latest run of a table.
    """
    if _is_databricks_platform():
        return _databricks_queries().query_latest_table_stats(
            datasource, table_name, connection_id=connection_id
        )

    init_db()
    engine = get_engine()
    
    with engine.connect() as conn:
        # 1. Get the latest execution_id and timestamp
        stmt = (
            select(dq_table_runs.c.execution_id, dq_table_runs.c.ts)
            .where(func.lower(dq_table_runs.c.datasource) == datasource.lower())
            .where(or_(
                func.lower(dq_table_runs.c.table_name) == table_name.lower(),
                func.lower(dq_table_runs.c.table_name).like(f"%{table_name.lower()}")
            ))
        )
        
        if connection_id:
            stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
            
        latest_run = conn.execute(stmt.order_by(dq_table_runs.c.ts.desc()).limit(1)).mappings().first()
        
        if not latest_run:
            return {
                "passed": 0,
                "failed": 0,
                "skipped": 0,
                "last_run": None
            }
        
        exec_id = latest_run["execution_id"]
        ts = latest_run["ts"]
        
        # 2. Count statuses for this execution
        stats = conn.execute(
            select(
                func.sum(case((dq_rule_results.c.status.in_(["RuleStatus.PASS", "PASS"]), 1), else_=0)).label("passed"),
                func.sum(case((dq_rule_results.c.status.in_(["RuleStatus.FAIL", "RuleStatus.ERROR", "FAIL", "ERROR"]), 1), else_=0)).label("failed"),
                func.sum(case((dq_rule_results.c.status.in_(["RuleStatus.SKIPPED", "SKIPPED"]), 1), else_=0)).label("skipped")
            )
            .where(dq_rule_results.c.execution_id == exec_id)
        ).mappings().first()
        
        return {
            "passed": int(stats["passed"] or 0),
            "failed": int(stats["failed"] or 0),
            "skipped": int(stats["skipped"] or 0),
            "last_run": ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
        }


def get_table_failure_streak(datasource: str, table_name: str, connection_id: str | None = None) -> int:
    """
    Calculates the streak of consecutive runs with at least one failure.
    """
    if _is_databricks_platform():
        return _databricks_queries().query_table_failure_streak(
            datasource, table_name, connection_id=connection_id
        )

    init_db()
    engine = get_engine()
    with engine.connect() as conn:
        stmt = (
            select(dq_table_runs.c.dq_score)
            .where(func.lower(dq_table_runs.c.datasource) == datasource.lower())
            .where(or_(
                func.lower(dq_table_runs.c.table_name) == table_name.lower(),
                func.lower(dq_table_runs.c.table_name).like(f"%{table_name.lower()}")
            ))
        )
        
        if connection_id:
            stmt = stmt.where(dq_table_runs.c.connection_id == connection_id)
            
        scores = conn.execute(stmt.order_by(dq_table_runs.c.ts.desc()).limit(30)).scalars().all()
        
        streak = 0
        for score in scores:
            if score < 100:
                streak += 1
            else:
                break
        return streak

