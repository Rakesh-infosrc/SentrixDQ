"""Databricks results artifact + table run store (connection-scoped Delta tables)."""

from __future__ import annotations

import gzip
import json
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from app.domain.schemas import RuleResult, TableRunResult
from app.providers.databricks.results_repository import DatabricksResultsRepository

logger = logging.getLogger(__name__)


def _blob_store():
    from app.core.container import get_platform_container

    return get_platform_container().blob_store


def _env() -> str:
    from app.core.config import get_settings

    return get_settings().environment.value


def _execution_date(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).date().isoformat()


def _safe_table_segment(table_name: str) -> str:
    return table_name.replace("/", "_").strip()


def _write_jsonl(rows: list[dict[str, Any]]) -> bytes:
    return gzip.compress(("\n".join(json.dumps(r, default=str) for r in rows) + "\n").encode("utf-8"))


def _repo_for_result(result: TableRunResult, datasource: str) -> DatabricksResultsRepository:
    connection_id = getattr(result, "connection_id", None)
    return DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=result.table_name)


def write_table_run(
    result: TableRunResult,
    *,
    lifecycle_metadata: dict[str, Any] | None = None,
) -> str:
    from app.services.persistence.execution_lifecycle import merge_lifecycle_into_table_run_metadata

    datasource = getattr(result, "datasource", None)
    if not datasource:
        raise ValueError("TableRunResult is missing datasource; cannot persist run.")
    exec_id = str(result.execution_id)
    connection_id = getattr(result, "connection_id", None)
    logger.info(
        "[DQ_PERSIST] table_runs write start execution_id=%s table_name=%s connection_id=%s",
        exec_id,
        result.table_name,
        connection_id,
    )
    repo = _repo_for_result(result, str(datasource))
    metadata = merge_lifecycle_into_table_run_metadata(result, lifecycle_metadata)
    repo.save_table_run(
        result,
        datasource=str(datasource),
        connection_id=connection_id,
        metadata=metadata,
    )
    logger.info(
        "[DQ_PERSIST] table_runs write success execution_id=%s table_name=%s connection_id=%s",
        exec_id,
        result.table_name,
        connection_id,
    )

    execution_date = _execution_date(result.execution_ts)
    key = (
        f"dq-results/env={_env()}/datasource={datasource}/"
        f"table={_safe_table_segment(result.table_name)}/execution_date={execution_date}/"
        f"{result.execution_id}.jsonl.gz"
    )
    row: dict[str, Any] = {
        "execution_id": exec_id,
        "execution_ts": result.execution_ts.isoformat(),
        "datasource": str(datasource),
        "table_name": result.table_name,
        "dq_score": float(result.dq_score),
    }
    for field in ["table_score", "metric_scores", "severity_scores", "score_denominators"]:
        val = getattr(result, field, None)
        if val is not None:
            row[field] = val
    try:
        return _blob_store().put_bytes(
            key, _write_jsonl([row]), content_type="application/json", content_encoding="gzip"
        )
    except Exception as exc:
        # Delta table_runs is authoritative for dashboard governance; UC Volume artifact is optional.
        logger.warning(
            "[DQ_PERSIST] table_runs artifact upload skipped execution_id=%s table_name=%s: %s",
            exec_id,
            result.table_name,
            exc,
        )
        return ""


def write_rule_results(
    execution_id: str,
    rule_results: list[RuleResult],
    *,
    env: str | None = None,
    datasource: str | None = None,
    table_name: str | None = None,
    execution_ts: datetime | None = None,
    connection_id: str | None = None,
) -> str:
    if not (env and datasource and table_name and execution_ts):
        raise RuntimeError("write_rule_results requires context (env/ds/table/ts).")
    execution_date = _execution_date(execution_ts)
    key = (
        f"dq-results/env={env}/datasource={datasource}/"
        f"table={_safe_table_segment(table_name)}/execution_date={execution_date}/"
        f"{execution_id}.rules.jsonl.gz"
    )
    rows = [
        {
            "execution_id": str(execution_id),
            "rule_id": rr.rule_id,
            "status": str(rr.status),
            "unexpected_count": rr.unexpected_count,
            "total_count": rr.total_count,
            "details_json": json.dumps(rr.details or {}, default=str),
        }
        for rr in rule_results
    ]
    if connection_id:
        repo = DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)
        for rr in rule_results:
            repo.save_rule_result(
                type(
                    "RuleExecutionResultLite",
                    (),
                    {
                        "execution_id": execution_id,
                        "datasource": datasource,
                        "table_name": table_name,
                        "connection_id": connection_id,
                        "rule_id": rr.rule_id,
                        "expectation": getattr(rr, "expectation", "") or rr.rule_id,
                        "status": str(rr.status),
                        "unexpected_count": rr.unexpected_count,
                        "total_count": rr.total_count,
                        "execution_ts": execution_ts,
                        "execution_duration_ms": getattr(rr, "execution_duration_ms", None),
                        "details_json": rr.details or {},
                    },
                )()
            )
    return _blob_store().put_bytes(key, _write_jsonl(rows), content_type="application/json", content_encoding="gzip")


def _iter_dates(days: int) -> list[str]:
    from datetime import timedelta

    today = datetime.now(timezone.utc).date()
    return [(today - timedelta(days=i)).isoformat() for i in range(max(1, int(days)))]


def read_last_n_days(
    env: str,
    datasource: str,
    table_name: str,
    days: int = 7,
    *,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    try:
        repo = DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)
        delta_rows = repo.read_table_runs_last_n_days(datasource, table_name, days=days)
        if delta_rows:
            return delta_rows
    except Exception:
        pass

    blob = _blob_store()
    out: list[dict[str, Any]] = []
    for dt in _iter_dates(days):
        prefix = (
            f"dq-results/env={env}/datasource={datasource}/"
            f"table={_safe_table_segment(table_name)}/execution_date={dt}/"
        )
        for key in blob.list_keys(prefix):
            if ".rules." in key:
                continue
            body = blob.get_bytes(key)
            if key.endswith(".gz"):
                body = gzip.decompress(body)
            out.extend(json.loads(line) for line in body.decode("utf-8").splitlines() if line.strip())
    out.sort(key=lambda r: r.get("execution_ts") or "", reverse=True)
    return out


def read_rule_results_for_execution(
    *, env: str, datasource: str, table_name: str, execution_ts: datetime, execution_id: str,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    if connection_id:
        try:
            repo = DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)
            rows = repo.read_rule_results_for_execution(execution_id)
            if rows:
                return rows
        except Exception:
            pass

    blob = _blob_store()
    execution_date = _execution_date(execution_ts)
    prefix = (
        f"dq-results/env={env}/datasource={datasource}/"
        f"table={_safe_table_segment(table_name)}/execution_date={execution_date}/{execution_id}.rules."
    )
    keys = blob.list_keys(prefix)
    if not keys:
        return []
    body = blob.get_bytes(keys[0])
    if keys[0].endswith(".gz"):
        body = gzip.decompress(body)
    return [json.loads(line) for line in body.decode("utf-8").splitlines() if line.strip()]


def write_failed_samples(
    execution_id: str,
    rule_id: str,
    rows: list[dict[str, Any]],
    *,
    env: str,
    datasource: str,
    table_name: str,
    execution_ts: datetime,
    connection_id: str | None = None,
    persist_delta: bool = True,
) -> str:
    if not rows:
        return ""
    key = f"dq-results/env={env}/samples/{execution_id}/{rule_id}.json"
    body = json.dumps(rows[:50], default=str, ensure_ascii=False).encode("utf-8")
    uri = _blob_store().put_bytes(key, body, content_type="application/json")
    if connection_id and persist_delta:
        repo = DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)
        repo.save_failed_samples(
            execution_id,
            rule_id,
            rows,
            table_name=table_name,
            artifact_uri=uri,
        )
    return uri


def read_failed_samples(uri: str, *, execution_id: str | None = None, rule_id: str | None = None, connection_id: str | None = None, datasource: str = "databricks") -> list[dict[str, Any]]:
    if execution_id and rule_id and connection_id:
        try:
            repo = DatabricksResultsRepository.for_connection(connection_id, datasource)
            rows = repo.read_failed_samples(execution_id, rule_id)
            if rows:
                return rows
        except Exception:
            pass
    try:
        parsed = urlparse(uri)
        key = parsed.path.lstrip("/") if parsed.scheme else uri
        body = _blob_store().get_bytes(key)
        parsed_rows = json.loads(body.decode("utf-8"))
        return parsed_rows if isinstance(parsed_rows, list) else []
    except Exception:
        return []
