"""
Rule execution results persistence.

Stores per-rule execution results with actual/expected values, duration, and
optional sample failed rows. Uses SQLite fallback unless the active platform store handles persistence.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.services.platform.store_factory import get_rule_results_store, get_results_store

logger = logging.getLogger(__name__)


@dataclass
class RuleExecutionResult:
    execution_id: UUID | str
    datasource: str
    table_name: str
    rule_id: str
    expectation: str
    status: str  # PASS | FAIL | ERROR
    connection_id: str | None = None
    expected_value: dict[str, Any] | None = None
    actual_value: dict[str, Any] | None = None
    unexpected_count: int | None = None
    total_count: int | None = None
    execution_ts: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    execution_duration_ms: float | None = None
    sample_failed_rows_uri: str | None = None  # S3 URI or inline JSON key
    details_json: dict[str, Any] | None = None
    explanation: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def coerce_execution_ts(value: Any) -> datetime:
    """Normalize Delta/JSON timestamps to timezone-aware datetime."""
    if value is None:
        return _utc_now()
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return _utc_now()
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return _utc_now()
    return _utc_now()


def format_execution_ts_iso(value: Any) -> str | None:
    if value is None:
        return None
    return coerce_execution_ts(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_rule_execution_result(r: dict[str, Any] | RuleExecutionResult) -> RuleExecutionResult:
    if isinstance(r, RuleExecutionResult):
        if not isinstance(r.execution_ts, datetime):
            return RuleExecutionResult(
                **{**r.__dict__, "execution_ts": coerce_execution_ts(r.execution_ts)}
            )
        return r
    payload = dict(r)
    payload["execution_ts"] = coerce_execution_ts(payload.get("execution_ts"))
    return RuleExecutionResult(**payload)


def _env() -> str:
    return get_settings().environment.value


def _safe_table(table_name: str) -> str:
    return table_name.replace("/", "_").strip()


# ---------------------------------------------------------------------------
# Legacy cloud implementation disabled in Databricks-only mode.
# ---------------------------------------------------------------------------
# PK = ENV#env#DS#ds#TABLE#table#RULE#rule_id  -> query latest / history by rule
# SK = TS#iso_ts#EXEC#exec_id                  -> sort by time desc
# GSI1: GSI1PK = EXEC#exec_id, GSI1SK = RULE#rule_id -> get by execution_id


def _ddb_table() -> str | None:
    return None


def _ddb_client():
    raise RuntimeError("Legacy cloud rule result storage has been removed.")


def _pk(env: str, datasource: str, table_name: str, rule_id: str) -> str:
    return f"ENV#{env}#DS#{datasource}#TABLE#{_safe_table(table_name)}#RULE#{rule_id}"


def _sk(execution_ts: datetime, execution_id: str) -> str:
    ts = execution_ts if execution_ts.tzinfo else execution_ts.replace(tzinfo=timezone.utc)
    iso = ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return f"TS#{iso}#EXEC#{execution_id}"


def _to_ddb_item(r: RuleExecutionResult) -> dict[str, Any]:
    exec_id = str(r.execution_id)
    ts = r.execution_ts if r.execution_ts.tzinfo else r.execution_ts.replace(tzinfo=timezone.utc)
    iso_ts = ts.isoformat()

    item = {
        "pk": {"S": _pk(_env(), r.datasource, r.table_name, r.rule_id)},
        "sk": {"S": _sk(r.execution_ts, exec_id)},
        "execution_id": {"S": exec_id},
        "datasource": {"S": r.datasource},
        "table_name": {"S": r.table_name},
        "rule_id": {"S": r.rule_id},
        "expectation": {"S": r.expectation},
        "status": {"S": r.status},
        "connection_id": {"S": r.connection_id or ""},
        "execution_ts": {"S": iso_ts},
        "GSI1PK": {"S": f"EXEC#{exec_id}"},
        "GSI1SK": {"S": f"RULE#{r.rule_id}"},
    }
    if r.expected_value is not None:
        item["expected_value"] = {"S": json.dumps(r.expected_value, separators=(",", ":"))}
    if r.actual_value is not None:
        item["actual_value"] = {"S": json.dumps(r.actual_value, separators=(",", ":"))}
    if r.unexpected_count is not None:
        item["unexpected_count"] = {"N": str(r.unexpected_count)}
    if r.total_count is not None:
        item["total_count"] = {"N": str(r.total_count)}
    if r.execution_duration_ms is not None:
        item["execution_duration_ms"] = {"N": str(r.execution_duration_ms)}
    if r.sample_failed_rows_uri:
        item["sample_failed_rows_uri"] = {"S": r.sample_failed_rows_uri}
    if r.details_json:
        item["details_json"] = {"S": json.dumps(r.details_json, separators=(",", ":"))}
    if r.explanation:
        item["explanation"] = {"S": r.explanation}
    return item


def _from_ddb_item(item: dict[str, Any]) -> RuleExecutionResult:
    def gs(k: str) -> str:
        v = item.get(k, {}).get("S")
        return str(v) if v is not None else ""

    def gn(k: str) -> float | None:
        v = item.get(k, {}).get("N")
        return float(v) if v is not None else None

    def gjson(k: str) -> dict[str, Any] | None:
        v = item.get(k, {}).get("S")
        if not v:
            return None
        try:
            return json.loads(v)
        except Exception:
            return None

    ts_raw = gs("execution_ts")
    try:
        execution_ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
    except Exception:
        execution_ts = _utc_now()

    return RuleExecutionResult(
        execution_id=gs("execution_id"),
        datasource=gs("datasource"),
        table_name=gs("table_name"),
        rule_id=gs("rule_id"),
        expectation=gs("expectation"),
        status=gs("status"),
        connection_id=gs("connection_id") or None,
        expected_value=gjson("expected_value"),
        actual_value=gjson("actual_value"),
        unexpected_count=int(gn("unexpected_count")) if gn("unexpected_count") is not None else None,
        total_count=int(gn("total_count")) if gn("total_count") is not None else None,
        execution_ts=execution_ts,
        execution_duration_ms=gn("execution_duration_ms"),
        sample_failed_rows_uri=gs("sample_failed_rows_uri") or None,
        details_json=gjson("details_json"),
        explanation=gs("explanation") or None,
    )


def _save_dynamodb(r: RuleExecutionResult) -> None:
    table = _ddb_table()
    if not table:
        return
    client = _ddb_client()
    client.put_item(TableName=table, Item=_to_ddb_item(r))


def _fetch_latest_dynamodb(datasource: str, table_name: str, rule_id: str) -> RuleExecutionResult | None:
    table = _ddb_table()
    if not table:
        return None
    client = _ddb_client()
    pk = _pk(_env(), datasource, table_name, rule_id)
    resp = client.query(
        TableName=table,
        KeyConditionExpression="pk = :pk",
        ExpressionAttributeValues={":pk": {"S": pk}},
        ScanIndexForward=False,
        Limit=1,
    )
    items = resp.get("Items") or []
    if not items:
        return None
    return _from_ddb_item(items[0])


def _fetch_history_dynamodb(
    datasource: str, table_name: str, rule_id: str, days: int = 7
) -> list[RuleExecutionResult]:
    table = _ddb_table()
    if not table:
        return []
    client = _ddb_client()
    pk = _pk(_env(), datasource, table_name, rule_id)
    since = (_utc_now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    sk_start = f"TS#{since}"
    resp = client.query(
        TableName=table,
        KeyConditionExpression="pk = :pk AND sk >= :sk",
        ExpressionAttributeValues={":pk": {"S": pk}, ":sk": {"S": sk_start}},
        ScanIndexForward=False,
    )
    out: list[RuleExecutionResult] = []
    for item in resp.get("Items") or []:
        out.append(_from_ddb_item(item))
    return out


def _fetch_by_execution_rule_dynamodb(execution_id: str, rule_id: str) -> RuleExecutionResult | None:
    table = _ddb_table()
    if not table:
        return None
    client = _ddb_client()
    gsi_name = "GSI1"
    resp = client.query(
        TableName=table,
        IndexName=gsi_name,
        KeyConditionExpression="GSI1PK = :pk AND GSI1SK = :sk",
        ExpressionAttributeValues={
            ":pk": {"S": f"EXEC#{execution_id}"},
            ":sk": {"S": f"RULE#{rule_id}"},
        },
        Limit=1,
    )
    items = resp.get("Items") or []
    if not items:
        return None
    return _from_ddb_item(items[0])


# ---------------------------------------------------------------------------
# SQLite fallback
# ---------------------------------------------------------------------------

_SQLITE_PATH = Path(__file__).resolve().parents[3] / "rule_results.db"

_sqlite_engine = None


def _get_sqlite_engine():
    global _sqlite_engine
    if _sqlite_engine is not None:
        return _sqlite_engine
    from sqlalchemy import create_engine  # type: ignore
    _SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _sqlite_engine = create_engine(
        f"sqlite:///{_SQLITE_PATH.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    _init_sqlite_schema()
    return _sqlite_engine


def _init_sqlite_schema() -> None:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS rule_execution_results (
                execution_id TEXT NOT NULL,
                datasource TEXT NOT NULL,
                table_name TEXT NOT NULL,
                connection_id TEXT,
                rule_id TEXT NOT NULL,
                expectation TEXT NOT NULL,
                status TEXT NOT NULL,
                expected_value TEXT,
                actual_value TEXT,
                unexpected_count INTEGER,
                total_count INTEGER,
                execution_ts TEXT NOT NULL,
                execution_duration_ms REAL,
                sample_failed_rows_uri TEXT,
                details_json TEXT,
                explanation TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (execution_id, rule_id)
            )
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_rule_results_table_rule_ts
            ON rule_execution_results(table_name, datasource, rule_id, execution_ts DESC)
        """))
        # Helper: Ensure columns exist in case table was created by older version
        try:
            conn.execute(text("ALTER TABLE rule_execution_results ADD COLUMN connection_id TEXT"))
        except Exception: pass
        try:
            conn.execute(text("ALTER TABLE rule_execution_results ADD COLUMN explanation TEXT"))
        except Exception: pass
        conn.commit()


def _save_sqlite(r: RuleExecutionResult) -> None:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    ts = r.execution_ts if r.execution_ts.tzinfo else r.execution_ts.replace(tzinfo=timezone.utc)
    with engine.connect() as conn:
        conn.execute(
            text("""
                INSERT OR REPLACE INTO rule_execution_results
                (execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
                 expected_value, actual_value, unexpected_count, total_count, execution_ts,
                 execution_duration_ms, sample_failed_rows_uri, details_json, explanation)
                VALUES (:eid, :ds, :tn, :cid, :rid, :exp, :status, :ev, :av, :uc, :tc, :ets, :dur, :uri, :det, :exp_msg)
            """),
            {
                "eid": str(r.execution_id),
                "ds": r.datasource,
                "tn": r.table_name,
                "cid": r.connection_id,
                "rid": r.rule_id,
                "exp": r.expectation,
                "status": r.status,
                "ev": json.dumps(r.expected_value) if r.expected_value else None,
                "av": json.dumps(r.actual_value) if r.actual_value else None,
                "uc": r.unexpected_count,
                "tc": r.total_count,
                "ets": ts.isoformat(),
                "dur": r.execution_duration_ms,
                "uri": r.sample_failed_rows_uri,
                "det": json.dumps(r.details_json) if r.details_json else None,
                "exp_msg": r.explanation,
            },
        )
        conn.commit()


def _fetch_latest_sqlite(datasource: str, table_name: str, rule_id: str, connection_id: str | None = None) -> RuleExecutionResult | None:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    where_clause = "datasource = :ds AND table_name = :tn AND rule_id = :rid"
    params = {"ds": datasource, "tn": table_name, "rid": rule_id}
    if connection_id:
        where_clause += " AND connection_id = :cid"
        params["cid"] = connection_id

    with engine.connect() as conn:
        row = conn.execute(
            text(f"""
                SELECT execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
                       expected_value, actual_value, unexpected_count, total_count, execution_ts,
                       execution_duration_ms, sample_failed_rows_uri, details_json, explanation
                FROM rule_execution_results
                WHERE {where_clause}
                ORDER BY execution_ts DESC LIMIT 1
            """),
            params,
        ).fetchone()
    if not row:
        return None
    return _row_to_result_sqlite(row)

def _fetch_all_latest_sqlite(datasource: str, table_name: str, connection_id: str | None = None) -> list[RuleExecutionResult]:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    where_clause = "datasource = :ds AND LOWER(table_name) = LOWER(:tn)"
    params = {"ds": datasource, "tn": table_name}
    if connection_id:
        where_clause += " AND connection_id = :cid"
        params["cid"] = connection_id

    with engine.connect() as conn:
        # Fetch the latest record for each rule in the table
        rows = conn.execute(
            text(f"""
                WITH ranked AS (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY rule_id ORDER BY execution_ts DESC) as rn
                    FROM rule_execution_results
                    WHERE {where_clause}
                )
                SELECT execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
                       expected_value, actual_value, unexpected_count, total_count, execution_ts,
                       execution_duration_ms, sample_failed_rows_uri, details_json, explanation
                FROM ranked
                WHERE rn = 1
            """),
            params,
        ).fetchall()
    return [_row_to_result_sqlite(r) for r in rows]


def _fetch_history_sqlite(
    datasource: str, table_name: str, rule_id: str, days: int = 7, connection_id: str | None = None
) -> list[RuleExecutionResult]:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    since = (_utc_now() - timedelta(days=days)).isoformat()
    where_clause = "datasource = :ds AND LOWER(table_name) = LOWER(:tn) AND rule_id = :rid AND execution_ts >= :since"
    params = {"ds": datasource, "tn": table_name, "rid": rule_id, "since": since}
    if connection_id:
        where_clause += " AND connection_id = :cid"
        params["cid"] = connection_id

    with engine.connect() as conn:
        rows = conn.execute(
            text(f"""
                SELECT execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
                       expected_value, actual_value, unexpected_count, total_count, execution_ts,
                       execution_duration_ms, sample_failed_rows_uri, details_json, explanation
                FROM rule_execution_results
                WHERE {where_clause}
                ORDER BY execution_ts DESC
            """),
            params,
        ).fetchall()
    return [_row_to_result_sqlite(r) for r in rows]


def _fetch_by_execution_rule_sqlite(execution_id: str, rule_id: str) -> RuleExecutionResult | None:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT execution_id, datasource, table_name, rule_id, expectation, status,
                       expected_value, actual_value, unexpected_count, total_count, execution_ts,
                       execution_duration_ms, sample_failed_rows_uri, details_json, explanation
                FROM rule_execution_results
                WHERE execution_id = :eid AND rule_id = :rid LIMIT 1
            """),
            {"eid": execution_id, "rid": rule_id},
        ).fetchone()
    if not row:
        return None
    return _row_to_result_sqlite(row)

def _fetch_table_history_sqlite(
    datasource: str, table_name: str, days: int = 7, connection_id: str | None = None
) -> list[RuleExecutionResult]:
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    since = (_utc_now() - timedelta(days=days)).isoformat()
    where_clause = "datasource = :ds AND LOWER(table_name) = LOWER(:tn) AND execution_ts >= :since"
    params = {"ds": datasource, "tn": table_name, "since": since}
    if connection_id:
        where_clause += " AND connection_id = :cid"
        params["cid"] = connection_id

    with engine.connect() as conn:
        rows = conn.execute(
            text(f"""
                SELECT execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
                       expected_value, actual_value, unexpected_count, total_count, execution_ts,
                       execution_duration_ms, sample_failed_rows_uri, details_json, explanation
                FROM rule_execution_results
                WHERE {where_clause}
                ORDER BY execution_ts DESC
            """),
            params,
        ).fetchall()
    return [_row_to_result_sqlite(r) for r in rows]


def _row_to_result_sqlite(row: Any) -> RuleExecutionResult:
    # execution_id, datasource, table_name, connection_id, rule_id, expectation, status,
    # expected_value, actual_value, unexpected_count, total_count, execution_ts,
    # execution_duration_ms, sample_failed_rows_uri, details_json, explanation
    execution_ts = _utc_now()
    if len(row) > 11 and row[11]:
        try:
            execution_ts = datetime.fromisoformat(str(row[11]).replace("Z", "+00:00"))
        except Exception:
            pass
    return RuleExecutionResult(
        execution_id=str(row[0]),
        datasource=str(row[1]),
        table_name=str(row[2]),
        connection_id=str(row[3]) if row[3] else None,
        rule_id=str(row[4]),
        expectation=str(row[5]),
        status=str(row[6]),
        expected_value=json.loads(row[7]) if row[7] else None,
        actual_value=json.loads(row[8]) if row[8] else None,
        unexpected_count=int(row[9]) if row[9] is not None else None,
        total_count=int(row[10]) if len(row) > 10 and row[10] is not None else None,
        execution_ts=execution_ts,
        execution_duration_ms=float(row[12]) if len(row) > 12 and row[12] is not None else None,
        sample_failed_rows_uri=str(row[13]) if len(row) > 13 and row[13] else None,
        details_json=json.loads(row[14]) if len(row) > 14 and row[14] else None,
        explanation=str(row[15]) if len(row) > 15 and row[15] else None,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _is_databricks() -> bool:
    return (get_settings().platform or "").lower() == "databricks"


def save_rule_result(result: RuleExecutionResult) -> None:
    """Persist a single rule execution result."""
    store = get_rule_results_store()
    if store:
        try:
            store.save_rule_result(result)
            return
        except Exception as e:
            logger.warning("Cloud store save_rule_result failed: %s", e)
            if not get_settings().enable_sqlite_rule_history_fallback:
                raise

    if _is_databricks():
        raise RuntimeError("Databricks rule result persistence failed and SQLite fallback is disabled")

    if _ddb_table():
        try:
            _save_dynamodb(result)
            return
        except Exception as e:
            logger.warning("Legacy cloud save_rule_result failed: %s", e)
            if not get_settings().enable_sqlite_rule_history_fallback:
                raise
    if get_settings().enable_sqlite_rule_history_fallback:
        _save_sqlite(result)
    else:
        raise RuntimeError("Rule result persistence failed and SQLite fallback is disabled")


def fetch_latest_table_results(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
    *,
    days: int = 90,
) -> list[RuleExecutionResult]:
    """Fetch latest status for every rule in the table efficiently."""
    store = get_rule_results_store()
    if store and hasattr(store, "fetch_all_latest_results"):
        try:
            history = store.fetch_all_latest_results(
                datasource, table_name, days=days, connection_id=connection_id
            )
            return [normalize_rule_execution_result(r) for r in history]
        except TypeError:
            try:
                history = store.fetch_all_latest_results(datasource, table_name, days=days)
                return [normalize_rule_execution_result(r) for r in history]
            except Exception as e:
                logger.warning("Cloud store fetch_all_latest failed: %s", e)
        except Exception as e:
            logger.warning("Cloud store fetch_all_latest failed: %s", e)

    if get_settings().enable_sqlite_rule_history_fallback:
        return _fetch_all_latest_sqlite(datasource, table_name, connection_id=connection_id)
    return []


def fetch_latest_rule_result(datasource: str, table_name: str, rule_id: str, connection_id: str | None = None) -> RuleExecutionResult | None:
    """Return the most recent execution result for the given table and rule."""
    store = get_rule_results_store()
    if store:
        try:
            res = store.fetch_latest_rule_result(
                datasource, table_name, rule_id, connection_id=connection_id
            )
            if res:
                return normalize_rule_execution_result(res)
        except TypeError:
            try:
                res = store.fetch_latest_rule_result(datasource, table_name, rule_id)
                if res:
                    return normalize_rule_execution_result(res)
            except Exception as e:
                logger.warning("Cloud store fetch_latest failed: %s", e)
        except Exception as e:
            logger.warning("Cloud store fetch_latest failed: %s", e)
    
    if _ddb_table():
        try:
            return _fetch_latest_dynamodb(datasource, table_name, rule_id)
        except Exception as e:
            logger.warning("Legacy cloud fetch_latest failed: %s", e)

    if _is_databricks():
        return None

    if get_settings().enable_sqlite_rule_history_fallback:
        res = _fetch_latest_sqlite(datasource, table_name, rule_id, connection_id=connection_id)
        if not res and connection_id:
            res = _fetch_latest_sqlite(datasource, table_name, rule_id, connection_id=None)
        return res
    return None


def fetch_rule_history(
    datasource: str, table_name: str, rule_id: str, days: int = 7, connection_id: str | None = None
) -> list[RuleExecutionResult]:
    """Return execution history for the rule in the last N days (newest first)."""
    store = get_rule_results_store()
    if store:
        try:
            history = store.fetch_rule_history(datasource, table_name, rule_id, days, connection_id=connection_id)
            return [normalize_rule_execution_result(r) for r in history]
        except TypeError:
            try:
                history = store.fetch_rule_history(datasource, table_name, rule_id, days)
                return [normalize_rule_execution_result(r) for r in history]
            except Exception as e:
                logger.warning("Cloud store fetch_history failed: %s", e)
        except Exception as e:
            logger.warning("Cloud store fetch_history failed: %s", e)

    if _is_databricks():
        return []

    if _ddb_table():
        try:
            return _fetch_history_dynamodb(datasource, table_name, rule_id, days)
        except Exception as e:
            logger.warning("Legacy cloud fetch_history failed: %s", e)

    if get_settings().enable_sqlite_rule_history_fallback:
        res = _fetch_history_sqlite(datasource, table_name, rule_id, days, connection_id=connection_id)
        if not res and connection_id:
            res = _fetch_history_sqlite(datasource, table_name, rule_id, days, connection_id=None)
        return res
    return []


def fetch_table_results_history(
    datasource: str, table_name: str, rule_ids: list[str] = [], days: int = 7, connection_id: str | None = None
) -> list[RuleExecutionResult]:
    """
    Return all rule execution results for the table in the last N days
    (for table-level trend: dq_score and failed_rule_count per run).
    """
    store = get_rule_results_store()
    if store and hasattr(store, "fetch_table_history"):
        try:
            history = store.fetch_table_history(datasource, table_name, days, connection_id=connection_id)
            return [normalize_rule_execution_result(r) for r in history]
        except TypeError:
            try:
                history = store.fetch_table_history(datasource, table_name, days)
                return [normalize_rule_execution_result(r) for r in history]
            except Exception as e:
                logger.warning("Cloud store fetch_table_history failed: %s", e)
        except Exception as e:
            logger.warning("Cloud store fetch_table_history failed: %s", e)

    if _is_databricks():
        return []

    if get_settings().enable_sqlite_rule_history_fallback:
        return _fetch_table_history_sqlite(datasource, table_name, days, connection_id=connection_id)
    return []


def fetch_failed_samples(execution_id: str, rule_id: str) -> tuple[list[dict[str, Any]], RuleExecutionResult | None]:
    """
    Return (sample failed rows, rule result record) for a rule run.
    Loads rows from Delta failed_samples or blob URI when sample_failed_rows_uri is set.
    """
    rec: RuleExecutionResult | None = None
    store = get_rule_results_store()
    if store:
        try:
            res = store.fetch_by_execution_rule(execution_id, rule_id)
            if res:
                rec = normalize_rule_execution_result(res)
        except Exception as e:
            logger.warning("Cloud store fetch by execution failed: %s", e)

    if rec is None and _ddb_table():
        try:
            rec = _fetch_by_execution_rule_dynamodb(execution_id, rule_id)
        except Exception as e:
            logger.warning("Legacy cloud fetch by execution failed: %s", e)

    if rec is None and not _is_databricks() and get_settings().enable_sqlite_rule_history_fallback:
        try:
            from sqlalchemy import text  # type: ignore
            engine = _get_sqlite_engine()
            with engine.connect() as conn:
                row = conn.execute(
                    text("""
                        SELECT execution_id, datasource, table_name, rule_id, expectation, status,
                               expected_value, actual_value, unexpected_count, total_count, execution_ts,
                               execution_duration_ms, sample_failed_rows_uri, details_json
                        FROM rule_execution_results
                        WHERE execution_id = :eid AND rule_id = :rid LIMIT 1
                    """),
                    {"eid": execution_id, "rid": rule_id},
                ).fetchone()
            if row:
                rec = _row_to_result_sqlite(row)
        except Exception as e:
            logger.warning("SQLite fetch by execution failed: %s", e)

    if rec is None:
        return [], None

    rows: list[dict[str, Any]] = []
    results_store = get_results_store()
    if hasattr(results_store, "read_failed_samples"):
        try:
            rows = results_store.read_failed_samples(
                rec.sample_failed_rows_uri or "",
                execution_id=execution_id,
                rule_id=rule_id,
                connection_id=rec.connection_id,
                datasource=rec.datasource,
            )
        except TypeError:
            if rec.sample_failed_rows_uri:
                rows = results_store.read_failed_samples(rec.sample_failed_rows_uri)
        except Exception as e:
            logger.warning("Failed to load failed samples from results store: %s", e)

    if rows:
        return rows, rec

    if not rec.sample_failed_rows_uri:
        return [], rec

    uri = rec.sample_failed_rows_uri
    if uri.startswith("s3://") or uri.startswith("gs://"):
        try:
            if hasattr(results_store, "read_failed_samples"):
                rows = results_store.read_failed_samples(uri)
        except Exception as e:
            logger.warning("Failed to load failed samples from cloud storage: %s", e)
    else:
        try:
            rows = json.loads(uri) if isinstance(uri, str) and uri.startswith("[") else []
        except Exception:
            pass
    return rows, rec


# ---------------------------------------------------------------------------
# Delete run history (for standalone script)
# ---------------------------------------------------------------------------


def _delete_run_history_dynamodb(
    datasource: str | None, table_name: str | None, dry_run: bool
) -> int:
    """Delete rule execution results from legacy cloud storage. Returns number of items deleted."""
    table = _ddb_table()
    if not table:
        return 0
    client = _ddb_client()
    env = _env()
    prefix = f"ENV#{env}#DS#"
    if datasource:
        prefix += f"{datasource}#TABLE#"
        if table_name:
            prefix += f"{_safe_table(table_name)}#"
    deleted = 0
    scan_kw: dict[str, Any] = {"TableName": table}
    if prefix and not prefix.endswith("#DS#"):
        # Filter to pk beginning with prefix (e.g. one table or one datasource)
        scan_kw["FilterExpression"] = "begins_with(pk, :prefix)"
        scan_kw["ExpressionAttributeValues"] = {":prefix": {"S": prefix}}
    elif table_name and not datasource:
        # Table only: filter by table_name attribute
        scan_kw["FilterExpression"] = "table_name = :tn"
        scan_kw["ExpressionAttributeValues"] = {":tn": {"S": table_name}}
    while True:
        resp = client.scan(**scan_kw)
        items = resp.get("Items") or []
        if not items:
            if "LastEvaluatedKey" not in resp:
                break
            scan_kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
            continue
        if dry_run:
            deleted += len(items)
            if "LastEvaluatedKey" not in resp:
                break
            scan_kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
            continue
        # BatchWriteItem accepts max 25 deletes per request
        for i in range(0, len(items), 25):
            chunk = items[i : i + 25]
            req: dict[str, Any] = {table: [{"DeleteRequest": {"Key": {"pk": it["pk"], "sk": it["sk"]}}} for it in chunk]}
            client.batch_write_item(RequestItems=req)
            deleted += len(chunk)
        if "LastEvaluatedKey" not in resp:
            break
        scan_kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return deleted


def _delete_run_history_sqlite(
    datasource: str | None, table_name: str | None, dry_run: bool
) -> int:
    """Delete rule execution results from SQLite. Returns number of rows deleted."""
    from sqlalchemy import text  # type: ignore
    engine = _get_sqlite_engine()
    if datasource is not None and table_name is not None:
        sql = "DELETE FROM rule_execution_results WHERE datasource = :ds AND table_name = :tn"
        params: dict[str, Any] = {"ds": datasource, "tn": table_name}
    elif datasource is not None:
        sql = "DELETE FROM rule_execution_results WHERE datasource = :ds"
        params = {"ds": datasource}
    elif table_name is not None:
        sql = "DELETE FROM rule_execution_results WHERE table_name = :tn"
        params = {"tn": table_name}
    else:
        sql = "DELETE FROM rule_execution_results"
        params = {}
    with engine.connect() as conn:
        if dry_run:
            if "WHERE" in sql:
                count_sql = "SELECT COUNT(*) FROM rule_execution_results WHERE " + sql.split("WHERE", 1)[1]
            else:
                count_sql = "SELECT COUNT(*) FROM rule_execution_results"
            row = conn.execute(text(count_sql), params).fetchone()
            return int(row[0]) if row else 0
        result = conn.execute(text(sql), params)
        deleted = result.rowcount
        conn.commit()
        return deleted or 0


def delete_run_history(
    datasource: str | None = None,
    table_name: str | None = None,
    dry_run: bool = False,
) -> tuple[int, int]:
    """
    Delete stored rule execution run history.

    - If both datasource and table_name are None: delete all runs (all tables).
    - If only datasource is set: delete all runs for that datasource.
    - If both are set: delete runs for that table only.

    Returns (legacy_cloud_deleted, sqlite_deleted). Use dry_run=True to only count.
    """
    ddb_count = 0
    sqlite_count = 0
    if _ddb_table():
        try:
            ddb_count = _delete_run_history_dynamodb(datasource, table_name, dry_run)
        except Exception as e:
            logger.warning("Legacy cloud delete_run_history failed: %s", e)
    try:
        sqlite_count = _delete_run_history_sqlite(datasource, table_name, dry_run)
    except Exception as e:
        logger.warning("SQLite delete_run_history failed: %s", e)
    return (ddb_count, sqlite_count)
