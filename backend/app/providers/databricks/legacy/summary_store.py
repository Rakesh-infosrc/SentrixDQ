"""Databricks table summary store (results.table_summaries)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.results_repository import DatabricksResultsRepository

_NS = "table_summaries"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _doc_id(datasource: str, table_name: str, connection_id: str | None = None) -> str:
    safe_ds = datasource.replace("/", "--")
    safe_table = table_name.replace("/", "--")
    return f"{connection_id}::{safe_ds}::{safe_table}" if connection_id else f"{safe_ds}__{safe_table}"


def _parse_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "datasource": doc.get("datasource") or "unknown",
        "table_name": doc.get("table_name") or "unknown_table",
        "connection_id": doc.get("connection_id") or "all",
        "latest_execution_id": doc.get("latest_execution_id"),
        "latest_ts": doc.get("latest_ts"),
        "latest_dq_score": doc.get("latest_dq_score"),
        "fail_count_24h": doc.get("fail_count_24h"),
        "last_failure_at": doc.get("last_failure_at"),
        "fail_count_24h_window": doc.get("fail_count_24h_window"),
        "fail_count_7d": doc.get("fail_count_7d"),
        "fail_count_30d": doc.get("fail_count_30d"),
        "anomaly_open_count": doc.get("anomaly_open_count"),
        "failed_rules": doc.get("failed_rules"),
        "last_run_status": doc.get("last_run_status"),
        "trend_7d": doc.get("trend_7d"),
        "updated_at": doc.get("updated_at"),
    }


def _repo(connection_id: str | None, datasource: str, *, table_name: str | None = None) -> DatabricksResultsRepository:
    return DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)


def _scoped_connection_ids(connection_id: str | list[str] | None) -> list[str]:
    if connection_id and connection_id != "all":
        if isinstance(connection_id, list):
            return [str(c) for c in connection_id if c]
        return [str(connection_id)]
    return []


def _list_summaries_for_connections(
    connection_ids: list[str],
    datasource: str | None,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    per_conn_limit = max(limit, 100)
    for cid in connection_ids:
        try:
            merged.extend(
                _repo(cid, datasource or "databricks").list_summaries(datasource, limit=per_conn_limit)
            )
        except Exception:
            continue
    merged.sort(key=lambda row: str(row.get("updated_at") or row.get("latest_ts") or ""), reverse=True)
    return merged[:limit]


def upsert_latest_summary(
    *,
    env: str,
    datasource: str,
    table_name: str,
    latest_execution_id: str,
    latest_ts: str,
    latest_dq_score: float,
    fail_count_24h: int,
    last_failure_at: str | None = None,
    fail_count_24h_window: int | None = None,
    fail_count_7d: int | None = None,
    fail_count_30d: int | None = None,
    anomaly_open_count: int,
    trend_7d: list[dict[str, Any]] | None = None,
    connection_id: str | None = None,
) -> dict[str, Any]:
    if connection_id:
        try:
            repo = _repo(connection_id, datasource, table_name=table_name)
            status = "FAILED" if int(fail_count_24h) > 0 else "SUCCESS"
            return repo.refresh_table_summary(
                datasource=datasource,
                table_name=table_name,
                latest_execution_id=latest_execution_id,
                latest_ts=datetime.fromisoformat(latest_ts.replace("Z", "+00:00")),
                latest_dq_score=float(latest_dq_score),
                failed_rules=int(fail_count_24h),
                last_run_status=status,
                fail_count_24h=int(fail_count_24h),
                last_failure_at=last_failure_at,
                fail_count_24h_window=fail_count_24h_window,
                fail_count_7d=fail_count_7d,
                fail_count_30d=fail_count_30d,
                anomaly_open_count=int(anomaly_open_count),
                trend_7d=trend_7d,
            )
        except Exception:
            pass

    raise RuntimeError(
        f"connection_id is required to upsert table summary for {datasource}/{table_name}"
    )


def get_summary(env: str, datasource: str, table_name: str, connection_id: str | None = None) -> dict[str, Any] | None:
    if not connection_id:
        return None
    try:
        doc = _repo(connection_id, datasource, table_name=table_name).get_summary(datasource, table_name)
        if doc:
            return doc
    except Exception:
        pass
    return None


def list_summaries(
    env: str,
    datasource: str | None = None,
    *,
    limit: int = 100,
    connection_id: str | list[str] | None = None,
) -> list[dict[str, Any]]:
    ids = _scoped_connection_ids(connection_id)
    if not ids:
        return []
    return _list_summaries_for_connections(ids, datasource, limit=limit)


def get_global_metrics(env: str, connection_id: str | list[str] | None = None) -> dict[str, Any]:
    from app.providers.databricks.legacy import config_store

    ids = _scoped_connection_ids(connection_id)
    config_docs = config_store.list_tables_by_connection(env, ids or None)
    summary_docs: list[dict[str, Any]] = []
    if ids:
        summary_docs = _list_summaries_for_connections(ids, None, limit=500)
    if ids:
        id_set = set(ids)
        config_docs = [
            d for d in config_docs
            if str((d.get("config_json") or {}).get("connection_id") or "") in id_set
        ]
        summary_docs = [d for d in summary_docs if str(d.get("connection_id") or "") in id_set]
    monitored_tables = {d.get("table_name") for d in config_docs if d.get("table_name")}
    total_rules = 0
    for doc in config_docs:
        total_rules += sum(
            1
            for rule in (doc.get("config_json") or {}).get("rules", [])
            if isinstance(rule, dict) and rule.get("enabled", True) is not False
        )
    total_score = sum(float(d.get("latest_dq_score") or 0.0) for d in summary_docs)
    for doc in summary_docs:
        if doc.get("table_name"):
            monitored_tables.add(doc["table_name"])
    return {
        "total_tables": len(monitored_tables),
        "total_rules": total_rules,
        "avg_dq_score": round(total_score / len(summary_docs), 2) if summary_docs else 100.0,
        "total_fail_count_24h": sum(int(d.get("fail_count_24h") or 0) for d in summary_docs),
        "total_anomalies_open": sum(int(d.get("anomaly_open_count") or 0) for d in summary_docs),
    }
