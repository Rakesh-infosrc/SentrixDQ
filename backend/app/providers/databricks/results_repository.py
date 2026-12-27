"""Connection-scoped Delta persistence for rule execution history."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.domain.history_models import HistoryStatus, RuleRunHistoryEntry
from app.domain.schemas import TableRunResult
from app.providers.databricks.connection_runtime import (
    ConnectionRuntime,
    parse_table_fqn,
    resolve_connection_runtime,
    results_fqn,
)
from app.providers.databricks.ddl import TABLE_SPECS
from app.providers.databricks.delta_store import dumps_json, loads_json
from app.providers.databricks.sql_client import quote_identifier

logger = logging.getLogger(__name__)

# Process-wide: avoid repeating CREATE SCHEMA / CREATE TABLE on every rule run.
_SCHEMA_ENSURED_CATALOGS: set[str] = set()
_REPO_CACHE: dict[str, "DatabricksResultsRepository"] = {}

_STALE_RUNNING_TTL_SECONDS = 15 * 60
_FAILED_STATUSES = ("FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR")
_PASS_STATUSES = ("PASS", "RuleStatus.PASS")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: Any) -> str:
    if isinstance(value, datetime):
        ts = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return ts.isoformat()
    return str(value) if value else _utc_now().isoformat()


def _to_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return _utc_now()


def _result_doc_id(execution_id: str, rule_id: str) -> str:
    return f"EXEC--{execution_id}--RULE--{rule_id}"


def _summary_doc_id(datasource: str, table_name: str, connection_id: str) -> str:
    safe_ds = datasource.replace("/", "--")
    safe_table = table_name.replace("/", "--")
    return f"{connection_id}::{safe_ds}::{safe_table}"


def _map_history_status(status: str) -> str:
    raw = str(status or "").lower().replace("rulestatus.", "")
    if raw in {"pass", "success", "passed"}:
        return "SUCCESS"
    if raw in {"fail", "failed", "error"}:
        return "FAILED"
    if raw == "running":
        return "RUNNING"
    if raw in {"skipped", "skip"}:
        return "SKIPPED"
    upper = raw.upper()
    if upper in {"PASS", "SUCCESS", "PASSED"}:
        return "SUCCESS"
    if upper in {"FAIL", "FAILED", "ERROR"}:
        return "FAILED"
    return upper or "FAILED"


def _map_ui_status(status: str) -> str:
    raw = str(status or "").lower().replace("rulestatus.", "").replace("historystatus.", "")
    if raw in {"pass", "success", "passed"}:
        return HistoryStatus.SUCCESS.value
    if raw in {"running"}:
        return HistoryStatus.RUNNING.value
    if raw in {"skipped", "skip"}:
        return HistoryStatus.SKIPPED.value
    return HistoryStatus.FAILED.value


def _resolve_event_status(row: dict[str, Any], doc: dict[str, Any]) -> str:
    """Prefer document_json status; reconcile with rows_failed when row column is stale."""
    doc_status = doc.get("status")
    if doc_status:
        mapped = _map_ui_status(str(doc_status))
        if mapped == HistoryStatus.SUCCESS.value:
            return mapped
    rows_failed = doc.get("rows_failed")
    rows_checked = doc.get("rows_checked")
    if rows_failed is not None and int(rows_failed) == 0:
        if rows_checked is None or int(rows_checked) >= 0:
            return HistoryStatus.SUCCESS.value
    if doc_status:
        return _map_ui_status(str(doc_status))
    row_status = row.get("status")
    if row_status:
        return _map_ui_status(str(row_status))
    return HistoryStatus.FAILED.value


class DatabricksResultsRepository:
    """Writes and reads execution history in the connection's Unity Catalog."""

    _RESULTS_TABLES = {
        "table_runs",
        "rule_results",
        "execution_events",
        "execution_metrics",
        "failed_samples",
        "table_summaries",
        "score_history",
    }

    def __init__(self, runtime: ConnectionRuntime) -> None:
        self.runtime = runtime
        self._schema_ready = False

    def _ensure_results_schema(self) -> None:
        catalog = self.runtime.catalog_name
        if self._schema_ready:
            return
        self.runtime.client.execute(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`results`")
        for spec in TABLE_SPECS:
            if spec.schema != "results" or spec.name not in self._RESULTS_TABLES:
                continue
            self.runtime.client.execute(spec.create_statement(catalog))
        self._schema_ready = True
        _SCHEMA_ENSURED_CATALOGS.add(catalog)
        logger.info("[databricks-results] ensured results schema catalog=%s", catalog)

    def _ensure_results_table(self, table_name: str) -> None:
        """CREATE TABLE IF NOT EXISTS for one results table (handles schema drift)."""
        if table_name not in self._RESULTS_TABLES:
            return
        catalog = self.runtime.catalog_name
        for spec in TABLE_SPECS:
            if spec.schema == "results" and spec.name == table_name:
                self.runtime.client.execute(spec.create_statement(catalog))
                return

    @classmethod
    def for_connection(
        cls,
        connection_id: str | None,
        datasource: str,
        *,
        table_name: str | None = None,
    ) -> DatabricksResultsRepository:
        runtime = resolve_connection_runtime(connection_id, datasource, table_name=table_name)
        cache_key = f"{runtime.connection_id or ''}:{runtime.catalog_name}"
        cached = _REPO_CACHE.get(cache_key)
        if cached is not None:
            return cached
        repo = cls(runtime)
        _REPO_CACHE[cache_key] = repo
        return repo

    def _fqn(self, schema: str, table: str) -> str:
        return results_fqn(self.runtime, schema, table)

    def _merge_row(self, schema: str, table: str, key_column: str, row: dict[str, Any]) -> None:
        self._ensure_results_schema()
        fqn = self._fqn(schema, table)
        key_value = row[key_column]
        self.runtime.client.merge_row(fqn, key_column, row)
        logger.info(
            "[databricks-results] upsert catalog=%s table=%s.%s key=%s=%s",
            self.runtime.catalog_name,
            schema,
            table,
            key_column,
            key_value,
        )

    def patch_run_lifecycle(self, execution_id: str, lifecycle: dict[str, Any]) -> None:
        """Patch lifecycle fields on an existing table_runs row (async persist)."""
        if not lifecycle:
            return
        self._ensure_results_schema()
        fqn = self._fqn("results", "table_runs")
        existing = self.runtime.client.fetch_one(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('run_id')} = ? LIMIT 1",
            (execution_id,),
        )
        if not existing:
            return
        from app.providers.databricks.delta_store import dumps_json, loads_json

        row = dict(existing)
        meta = loads_json(row.get("metadata_json"))
        meta.update(lifecycle)
        doc = loads_json(row.get("document_json"))
        doc.update(lifecycle)
        row["metadata_json"] = dumps_json(meta)
        row["document_json"] = dumps_json(doc)
        self._merge_row("results", "table_runs", "run_id", row)

    def _build_rule_result_row(self, r: Any) -> dict[str, Any]:
        exec_id = str(r.execution_id)
        rule_id = str(r.rule_id)
        result_id = _result_doc_id(exec_id, rule_id)
        ts = _to_dt(getattr(r, "execution_ts", None))
        ts_iso = ts.isoformat()
        catalog_name, schema_name, _leaf_table = parse_table_fqn(r.table_name)
        unexpected = getattr(r, "unexpected_count", None)
        total = getattr(r, "total_count", None)
        passed = None
        if total is not None and unexpected is not None:
            passed = max(int(total) - int(unexpected), 0)
        details = getattr(r, "details_json", None) or {}
        document = {
            "result_id": result_id,
            "run_id": exec_id,
            "execution_id": exec_id,
            "rule_id": rule_id,
            "datasource": r.datasource,
            "table_name": r.table_name,
            "connection_id": self.runtime.connection_id,
            "expectation": r.expectation,
            "status": str(r.status).upper().replace("RULESTATUS.", ""),
            "expected_value": getattr(r, "expected_value", None),
            "actual_value": getattr(r, "actual_value", None),
            "unexpected_count": unexpected,
            "total_count": total,
            "execution_ts": ts_iso,
            "execution_duration_ms": getattr(r, "execution_duration_ms", None),
            "sample_failed_rows_uri": getattr(r, "sample_failed_rows_uri", None),
            "details_json": details,
            "explanation": getattr(r, "explanation", None),
        }
        return {
            "result_id": result_id,
            "doc_id": result_id,
            "run_id": exec_id,
            "execution_id": exec_id,
            "rule_id": rule_id,
            "rule_name": details.get("rule_name") or rule_id,
            "connection_id": self.runtime.connection_id,
            "datasource": r.datasource,
            "catalog_name": catalog_name,
            "schema_name": schema_name,
            "table_name": r.table_name,
            "column_name": details.get("column"),
            "rule_type": details.get("rule_type") or r.expectation,
            "expectation": r.expectation,
            "status": str(r.status).upper().replace("RULESTATUS.", ""),
            "failed_count": int(unexpected) if unexpected is not None else None,
            "passed_count": passed,
            "unexpected_count": int(unexpected) if unexpected is not None else None,
            "total_count": int(total) if total is not None else None,
            "execution_time_ms": getattr(r, "execution_duration_ms", None),
            "severity": details.get("severity"),
            "execution_ts": ts_iso,
            "created_at": ts_iso,
            "result_date": ts.date().isoformat(),
            "details_json": dumps_json(details),
            "document_json": dumps_json(document),
        }

    def save_rule_result(self, r: Any) -> None:
        row = self._build_rule_result_row(r)
        self._merge_row("results", "rule_results", "result_id", row)

    def _bulk_insert_rows(
        self,
        schema: str,
        table: str,
        rows: list[dict[str, Any]],
        *,
        batch_size: int = 50,
    ) -> int:
        if not rows:
            return 0
        self._ensure_results_schema()
        fqn = self._fqn(schema, table)
        columns = list(rows[0].keys())
        column_sql = ", ".join(quote_identifier(c) for c in columns)
        inserted = 0
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset : offset + batch_size]
            value_groups: list[str] = []
            params: list[Any] = []
            for row in batch:
                placeholders = ", ".join("?" for _ in columns)
                value_groups.append(f"({placeholders})")
                params.extend(row[c] for c in columns)
            insert_sql = (
                f"INSERT INTO {fqn} ({column_sql}) VALUES {', '.join(value_groups)}"
            )
            self.runtime.client.execute(insert_sql, tuple(params))
            inserted += len(batch)
        logger.info(
            "[databricks-results] bulk_insert catalog=%s table=%s.%s rows=%d",
            self.runtime.catalog_name,
            schema,
            table,
            inserted,
        )
        return inserted

    def save_rule_results_bulk(self, results: list[Any]) -> int:
        """Replace all rule_results for an execution_id, then bulk-insert rows."""
        if not results:
            return 0
        exec_id = str(results[0].execution_id)
        rows = [self._build_rule_result_row(r) for r in results]
        fqn = self._fqn("results", "rule_results")
        self._ensure_results_schema()
        self.runtime.client.execute(
            f"DELETE FROM {fqn} WHERE {quote_identifier('execution_id')} = ?",
            (exec_id,),
        )
        return self._bulk_insert_rows("results", "rule_results", rows)

    def _build_execution_event_row(
        self,
        entry: RuleRunHistoryEntry,
        *,
        message: str | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        event_id = event_id or str(uuid.uuid4())
        ts = _to_dt(entry.end_time or entry.start_time or entry.created_at)
        status = _map_history_status(str(getattr(entry.status, "value", entry.status)))
        if status == "FAILED" and str(entry.status).lower() == "skipped":
            status = "FAILED"
        return {
            "event_id": event_id,
            "run_id": entry.run_id,
            "rule_id": entry.rule_id,
            "connection_id": self.runtime.connection_id,
            "datasource": entry.warehouse_type or self.runtime.datasource,
            "table_name": entry.table_name,
            "status": status,
            "message": message or entry.error_message or entry.explanation,
            "event_timestamp": ts.isoformat(),
            "document_json": dumps_json(entry.model_dump(mode="json")),
        }

    def save_execution_events_bulk(self, entries: list[RuleRunHistoryEntry]) -> int:
        """Bulk-append execution timeline events (RUNNING + final per rule)."""
        if not entries:
            return 0
        rows: list[dict[str, Any]] = []
        for entry in entries:
            status_raw = str(getattr(entry.status, "value", entry.status)).lower().replace(
                "historystatus.", ""
            )
            if status_raw == HistoryStatus.RUNNING.value:
                rows.append(
                    self._build_execution_event_row(
                        entry, message="Rule execution started"
                    )
                )
                continue
            final_status = (
                "SUCCESS" if status_raw in {"success", "pass", "passed"} else "FAILED"
            )
            rows.append(
                self._build_execution_event_row(
                    entry,
                    message=entry.error_message
                    or entry.explanation
                    or f"Rule execution {final_status.lower()}",
                )
            )
        return self._bulk_insert_rows("results", "execution_events", rows)

    def save_failed_samples_bulk(self, batches: list[Any]) -> int:
        """Bulk-insert failed sample rows for one or more rules."""
        if not batches:
            return 0
        now = _utc_now().isoformat()
        rows: list[dict[str, Any]] = []
        for batch in batches:
            execution_id = str(batch.execution_id)
            rule_id = str(batch.rule_id)
            table_name = batch.table_name
            artifact_uri = getattr(batch, "artifact_uri", None)
            result_key = _result_doc_id(execution_id, rule_id)
            for idx, record in enumerate(batch.rows[:50]):
                sample_id = f"{result_key}::sample::{idx}"
                rows.append(
                    {
                        "sample_id": sample_id,
                        "result_id": result_key,
                        "run_id": execution_id,
                        "execution_id": execution_id,
                        "rule_id": rule_id,
                        "connection_id": self.runtime.connection_id,
                        "table_name": table_name,
                        "failed_record_json": dumps_json(record),
                        "artifact_uri": artifact_uri,
                        "created_at": now,
                        "document_json": dumps_json({"record": record}),
                    }
                )
        return self._bulk_insert_rows("results", "failed_samples", rows)

    def _row_to_result_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        doc = loads_json(row.get("document_json"))
        if doc:
            return {
                "execution_id": doc.get("execution_id") or row.get("execution_id"),
                "datasource": doc.get("datasource") or row.get("datasource"),
                "table_name": doc.get("table_name") or row.get("table_name"),
                "connection_id": doc.get("connection_id") or row.get("connection_id"),
                "rule_id": doc.get("rule_id") or row.get("rule_id"),
                "expectation": doc.get("expectation") or row.get("expectation"),
                "status": doc.get("status") or row.get("status"),
                "expected_value": doc.get("expected_value"),
                "actual_value": doc.get("actual_value"),
                "unexpected_count": doc.get("unexpected_count", row.get("unexpected_count")),
                "total_count": doc.get("total_count", row.get("total_count")),
                "execution_ts": doc.get("execution_ts") or row.get("execution_ts"),
                "execution_duration_ms": doc.get("execution_duration_ms", row.get("execution_time_ms")),
                "sample_failed_rows_uri": doc.get("sample_failed_rows_uri"),
                "details_json": doc.get("details_json") or loads_json(row.get("details_json")),
                "explanation": doc.get("explanation"),
            }
        return {
            "execution_id": row.get("execution_id"),
            "datasource": row.get("datasource"),
            "table_name": row.get("table_name"),
            "connection_id": row.get("connection_id"),
            "rule_id": row.get("rule_id"),
            "expectation": row.get("expectation"),
            "status": row.get("status"),
            "unexpected_count": row.get("unexpected_count"),
            "total_count": row.get("total_count"),
            "execution_ts": row.get("execution_ts"),
            "execution_duration_ms": row.get("execution_time_ms"),
            "details_json": loads_json(row.get("details_json")),
        }

    def _query_rule_results(
        self,
        *,
        datasource: str,
        table_name: str,
        rule_id: str | None = None,
        since: datetime | None = None,
        status_in: tuple[str, ...] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_results_schema()
        fqn = self._fqn("results", "rule_results")
        clauses = [
            f"{quote_identifier('connection_id')} = ?",
            f"{quote_identifier('datasource')} = ?",
            f"{quote_identifier('table_name')} = ?",
        ]
        params: list[Any] = [self.runtime.connection_id, datasource, table_name]
        if rule_id:
            clauses.append(f"{quote_identifier('rule_id')} = ?")
            params.append(rule_id)
        if since is not None:
            clauses.append(f"{quote_identifier('execution_ts')} >= ?")
            params.append(since.isoformat())
        if status_in:
            placeholders = ", ".join("?" for _ in status_in)
            clauses.append(f"{quote_identifier('status')} IN ({placeholders})")
            params.extend(status_in)
        limit_sql = f" LIMIT {int(limit)}" if limit else ""
        sql = (
            f"SELECT * FROM {fqn} WHERE {' AND '.join(clauses)} "
            f"ORDER BY {quote_identifier('execution_ts')} DESC{limit_sql}"
        )
        rows = self.runtime.client.fetch_all(sql, tuple(params))
        return [self._row_to_result_dict(row) for row in rows]

    def fetch_latest_rule_result(self, datasource: str, table_name: str, rule_id: str) -> dict[str, Any] | None:
        rows = self._query_rule_results(datasource=datasource, table_name=table_name, rule_id=rule_id, limit=1)
        return rows[0] if rows else None

    def fetch_all_latest_results(self, datasource: str, table_name: str, *, days: int = 90) -> list[dict[str, Any]]:
        since = _utc_now() - timedelta(days=max(1, int(days)))
        fqn = self._fqn("results", "rule_results")
        sql = f"""
            SELECT * FROM (
                SELECT *,
                    ROW_NUMBER() OVER (
                        PARTITION BY {quote_identifier('rule_id')}
                        ORDER BY {quote_identifier('execution_ts')} DESC
                    ) AS rn
                FROM {fqn}
                WHERE {quote_identifier('connection_id')} = ?
                  AND {quote_identifier('datasource')} = ?
                  AND {quote_identifier('table_name')} = ?
                  AND {quote_identifier('execution_ts')} >= ?
            ) ranked
            WHERE rn = 1
            ORDER BY {quote_identifier('execution_ts')} DESC
        """
        rows = self.runtime.client.fetch_all(
            sql,
            (
                self.runtime.connection_id,
                datasource,
                table_name,
                since.isoformat(),
            ),
        )
        return [self._row_to_result_dict(row) for row in rows]

    def fetch_rule_history(
        self,
        datasource: str,
        table_name: str,
        rule_id: str,
        days: int = 7,
    ) -> list[dict[str, Any]]:
        since = _utc_now() - timedelta(days=max(1, int(days)))
        return self._query_rule_results(
            datasource=datasource,
            table_name=table_name,
            rule_id=rule_id,
            since=since,
        )

    def fetch_table_history(self, datasource: str, table_name: str, days: int = 7) -> list[dict[str, Any]]:
        since = _utc_now() - timedelta(days=max(1, int(days)))
        return self._query_rule_results(datasource=datasource, table_name=table_name, since=since)

    def fetch_by_execution_rule(self, execution_id: str, rule_id: str) -> dict[str, Any] | None:
        fqn = self._fqn("results", "rule_results")
        row = self.runtime.client.fetch_one(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('result_id')} = ? LIMIT 1",
            (_result_doc_id(execution_id, rule_id),),
        )
        return self._row_to_result_dict(row) if row else None

    def fetch_recent_failures(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._fetch_recent_failures(limit)

    def _fetch_recent_failures(self, limit: int) -> list[dict[str, Any]]:
        fqn = self._fqn("results", "rule_results")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
            f"AND {quote_identifier('status')} IN ('FAIL', 'ERROR') "
            f"ORDER BY {quote_identifier('execution_ts')} DESC LIMIT ?",
            (self.runtime.connection_id, max(1, int(limit))),
        )
        return [self._row_to_result_dict(row) for row in rows]

    def save_execution_event(self, entry: RuleRunHistoryEntry, *, message: str | None = None) -> None:
        event_id = str(uuid.uuid4())
        ts = _to_dt(entry.end_time or entry.start_time or entry.created_at)
        status = _map_history_status(str(getattr(entry.status, "value", entry.status)))
        if status == "FAILED" and str(entry.status).lower() == "skipped":
            status = "FAILED"
        row = {
            "event_id": event_id,
            "run_id": entry.run_id,
            "rule_id": entry.rule_id,
            "connection_id": self.runtime.connection_id,
            "datasource": entry.warehouse_type or self.runtime.datasource,
            "table_name": entry.table_name,
            "status": status,
            "message": message or entry.error_message or entry.explanation,
            "event_timestamp": ts.isoformat(),
            "document_json": dumps_json(entry.model_dump(mode="json")),
        }
        self._merge_row("results", "execution_events", "event_id", row)

    def save_history_entry(self, entry: RuleRunHistoryEntry) -> None:
        status_raw = str(getattr(entry.status, "value", entry.status)).lower().replace("historystatus.", "")
        if status_raw == HistoryStatus.RUNNING.value:
            self.save_execution_event(entry, message="Rule execution started")
            return
        final_status = "SUCCESS" if status_raw in {"success", "pass", "passed"} else "FAILED"
        self.save_execution_event(
            entry,
            message=entry.error_message or entry.explanation or f"Rule execution {final_status.lower()}",
        )

    def fetch_table_execution_history(
        self,
        table_name: str,
        *,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """Return UI-shaped run history entries from execution_events + rule_results."""
        try:
            self._ensure_results_schema()
        except Exception as exc:
            logger.warning(
                "[databricks-results] could not ensure results schema catalog=%s: %s",
                self.runtime.catalog_name,
                exc,
            )
            return []

        events_fqn = self._fqn("results", "execution_events")
        lim = max(1, int(limit))
        try:
            event_rows = self.runtime.client.fetch_all(
                f"""
                SELECT * FROM (
                    SELECT *,
                        ROW_NUMBER() OVER (
                            PARTITION BY {quote_identifier('run_id')}, {quote_identifier('rule_id')}
                            ORDER BY {quote_identifier('event_timestamp')} DESC
                        ) AS rn
                    FROM {events_fqn}
                    WHERE {quote_identifier('connection_id')} = ?
                      AND {quote_identifier('table_name')} = ?
                ) ranked
                WHERE rn = 1
                ORDER BY {quote_identifier('event_timestamp')} DESC
                LIMIT ?
                """,
                (self.runtime.connection_id, table_name, lim),
            )
        except Exception as exc:
            msg = str(exc)
            if "DELTA_TABLE_NOT_FOUND" in msg or "TABLE_OR_VIEW_NOT_FOUND" in msg:
                logger.warning(
                    "[databricks-results] execution_events missing catalog=%s; returning empty history",
                    self.runtime.catalog_name,
                )
                try:
                    self._ensure_results_table("execution_events")
                except Exception:
                    pass
                return []
            raise
        latest_by_run: dict[str, dict[str, Any]] = {}
        for row in event_rows:
            run_id = str(row.get("run_id") or "")
            if not run_id:
                continue
            key = f"{run_id}::{row.get('rule_id')}"
            doc = loads_json(row.get("document_json"))
            start_time = doc.get("start_time") or row.get("event_timestamp")
            end_time = doc.get("end_time")
            status = _resolve_event_status(row, doc)
            if status == HistoryStatus.RUNNING.value:
                start_dt = _to_dt(start_time)
                if (_utc_now() - start_dt).total_seconds() > _STALE_RUNNING_TTL_SECONDS:
                    status = HistoryStatus.FAILED.value
                    end_time = _utc_now().isoformat()
            latest_by_run[key] = {
                "run_id": run_id,
                "rule_id": row.get("rule_id"),
                "table_name": table_name,
                "connection_id": self.runtime.connection_id,
                "status": status,
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": doc.get("duration_seconds"),
                "rows_checked": doc.get("rows_checked"),
                "rows_failed": doc.get("rows_failed"),
                "launch_type": doc.get("launch_type") or "manual",
                "run_as": doc.get("run_as") or "system",
                "expectation_type": doc.get("expectation_type"),
                "threshold_value": doc.get("threshold_value"),
                "warehouse_type": doc.get("warehouse_type"),
                "error_message": doc.get("error_message"),
                "explanation": doc.get("explanation"),
            }

        if latest_by_run:
            combined = list(latest_by_run.values())
            combined.sort(key=lambda x: _to_dt(x.get("start_time")), reverse=True)
            return combined[:lim]

        # Fallback: completed runs from rule_results when no timeline events exist.
        results = self._query_rule_results(
            datasource=self.runtime.datasource,
            table_name=table_name,
            since=_utc_now() - timedelta(days=30),
            limit=limit,
        )
        shaped: list[dict[str, Any]] = []
        for rec in results:
            shaped.append({
                "run_id": str(rec.get("execution_id")),
                "rule_id": rec.get("rule_id"),
                "table_name": table_name,
                "connection_id": self.runtime.connection_id,
                "status": _map_ui_status(str(rec.get("status"))),
                "start_time": rec.get("execution_ts"),
                "duration_seconds": (rec.get("execution_duration_ms") or 0) / 1000.0,
                "launch_type": "manual",
                "run_as": "system",
                "rows_checked": rec.get("total_count"),
                "rows_failed": rec.get("unexpected_count"),
                "expectation_type": rec.get("expectation"),
            })
        return shaped[:limit]

    def _failed_status_sql(self) -> str:
        return ", ".join(f"'{s}'" for s in _FAILED_STATUSES)

    def _pass_status_sql(self) -> str:
        return ", ".join(f"'{s}'" for s in _PASS_STATUSES)

    def save_score_history(
        self,
        *,
        datasource: str,
        table_name: str,
        execution_id: str,
        dq_score: float,
        recorded_at: datetime,
    ) -> None:
        score_id = f"{execution_id}::score"
        ts_iso = recorded_at.isoformat()
        document = {
            "score_id": score_id,
            "connection_id": self.runtime.connection_id,
            "datasource": datasource,
            "table_name": table_name,
            "dq_score": float(dq_score),
            "recorded_at": ts_iso,
            "execution_id": execution_id,
        }
        row = {
            "score_id": score_id,
            "connection_id": self.runtime.connection_id,
            "datasource": datasource,
            "table_name": table_name,
            "dq_score": float(dq_score),
            "recorded_at": ts_iso,
            "score_date": recorded_at.date().isoformat(),
            "document_json": dumps_json(document),
        }
        self._merge_row("results", "score_history", "score_id", row)

    def read_score_history(
        self,
        datasource: str,
        table_name: str,
        *,
        days: int = 30,
    ) -> list[dict[str, Any]]:
        since = (_utc_now() - timedelta(days=max(1, int(days)))).date().isoformat()
        fqn = self._fqn("results", "score_history")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
            f"AND {quote_identifier('datasource')} = ? "
            f"AND {quote_identifier('table_name')} = ? "
            f"AND {quote_identifier('score_date')} >= ? "
            f"ORDER BY {quote_identifier('recorded_at')} DESC",
            (self.runtime.connection_id, datasource, table_name, since),
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            doc = loads_json(r.get("document_json"))
            entry: dict[str, Any] = {
                "execution_id": doc.get("execution_id"),
                "execution_ts": r.get("recorded_at"),
                "dq_score": r.get("dq_score"),
                "datasource": r.get("datasource"),
                "table_name": r.get("table_name"),
            }
            for key in (
                "table_score",
                "metric_scores",
                "severity_scores",
                "score_denominators",
                "high_score",
                "med_score",
                "low_score",
                "failed_high_count",
                "failed_total_count",
            ):
                if key in doc and doc[key] is not None:
                    entry[key] = doc[key]
            out.append(entry)
        return out

    def save_execution_metrics(
        self,
        execution_id: str,
        metrics: dict[str, float | int],
        *,
        recorded_at: datetime | None = None,
    ) -> None:
        if not metrics:
            return
        self._ensure_results_table("execution_metrics")
        ts = recorded_at or _utc_now()
        ts_iso = ts.isoformat()
        rows: list[dict[str, Any]] = []
        for name, value in metrics.items():
            metric_id = f"{execution_id}::{name}"
            document = {
                "metric_id": metric_id,
                "execution_id": execution_id,
                "connection_id": self.runtime.connection_id,
                "metric_name": str(name),
                "metric_value": float(value),
                "recorded_at": ts_iso,
            }
            rows.append({
                "metric_id": metric_id,
                "execution_id": execution_id,
                "connection_id": self.runtime.connection_id,
                "metric_name": str(name),
                "metric_value": float(value),
                "recorded_at": ts_iso,
                "document_json": dumps_json(document),
            })
        for row in rows:
            self._merge_row("results", "execution_metrics", "metric_id", row)

    def read_execution_metrics(self, execution_id: str) -> list[dict[str, Any]]:
        fqn = self._fqn("results", "execution_metrics")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('execution_id')} = ? "
            f"ORDER BY {quote_identifier('metric_name')} ASC",
            (execution_id,),
        )
        return [
            {
                "metric_name": r.get("metric_name"),
                "metric_value": r.get("metric_value"),
                "recorded_at": r.get("recorded_at"),
            }
            for r in rows
        ]

    def read_rule_results_for_execution(self, execution_id: str) -> list[dict[str, Any]]:
        fqn = self._fqn("results", "rule_results")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('execution_id')} = ? "
            f"ORDER BY {quote_identifier('rule_id')} ASC",
            (execution_id,),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            rec = self._row_to_result_dict(row)
            out.append({
                "execution_id": rec.get("execution_id"),
                "rule_id": rec.get("rule_id"),
                "status": rec.get("status"),
                "expectation": rec.get("expectation"),
                "unexpected_count": rec.get("unexpected_count"),
                "total_count": rec.get("total_count"),
                "details_json": json.dumps(rec.get("details_json") or {}),
            })
        return out

    def get_run(self, execution_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        runs_fqn = self._fqn("results", "table_runs")
        run_row = self.runtime.client.fetch_one(
            f"SELECT * FROM {runs_fqn} WHERE {quote_identifier('execution_id')} = ? LIMIT 1",
            (execution_id,),
        )
        if not run_row:
            return None, []
        metadata = loads_json(run_row.get("metadata_json"))
        run = {
            "execution_id": run_row.get("execution_id") or run_row.get("run_id"),
            "ts": run_row.get("execution_ts") or run_row.get("started_at"),
            "datasource": run_row.get("datasource"),
            "table_name": run_row.get("table_name"),
            "dq_score": run_row.get("dq_score"),
            "connection_id": run_row.get("connection_id"),
            "metadata": metadata,
        }
        rules_fqn = self._fqn("results", "rule_results")
        rule_rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {rules_fqn} WHERE {quote_identifier('execution_id')} = ?",
            (execution_id,),
        )
        rules: list[dict[str, Any]] = []
        for row in rule_rows:
            rec = self._row_to_result_dict(row)
            rules.append({
                "rule_id": rec.get("rule_id"),
                "status": rec.get("status"),
                "expectation": rec.get("expectation"),
                "unexpected_count": rec.get("unexpected_count"),
                "total_count": rec.get("total_count"),
                "details": rec.get("details_json") or {},
            })
        return run, rules

    def get_table_history(
        self,
        datasource: str,
        table_name: str,
        days: int,
        *,
        connection_id: str | None = None,
    ) -> list[dict[str, Any]]:
        from app.services.cache.metadata import get_metadata_cache_service, keys

        cache_key = keys.execution_history(self.runtime.connection_id, table_name, days)

        def _load() -> list[dict[str, Any]]:
            return self._get_table_history_uncached(datasource, table_name, days)

        return (
            get_metadata_cache_service().get_or_load(
                cache_key, namespace="execution_history", loader=_load
            )
            or []
        )

    def _get_table_history_uncached(
        self,
        datasource: str,
        table_name: str,
        days: int,
    ) -> list[dict[str, Any]]:
        cutoff = _utc_now() - timedelta(days=max(0, int(days)))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        sql = f"""
            SELECT tr.*, COALESCE(fc.failed_count, 0) AS failed_count
            FROM {runs_fqn} tr
            LEFT JOIN (
                SELECT {quote_identifier('execution_id')},
                       COUNT(*) AS failed_count
                FROM {rules_fqn}
                WHERE {quote_identifier('status')} IN ({failed_sql})
                GROUP BY {quote_identifier('execution_id')}
            ) fc ON tr.{quote_identifier('execution_id')} = fc.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND LOWER(tr.{quote_identifier('datasource')}) = LOWER(?)
              AND (
                LOWER(tr.{quote_identifier('table_name')}) = LOWER(?)
                OR LOWER(tr.{quote_identifier('table_name')}) LIKE CONCAT('%', LOWER(?), '%')
              )
              AND tr.{quote_identifier('execution_ts')} >= ?
            ORDER BY tr.{quote_identifier('execution_ts')} DESC
        """
        params: tuple[Any, ...] = (
            self.runtime.connection_id,
            datasource,
            table_name,
            table_name,
            cutoff.isoformat(),
        )
        rows = self.runtime.client.fetch_all(sql, params)
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append({
                "execution_id": row.get("execution_id") or row.get("run_id"),
                "ts": row.get("execution_ts") or row.get("started_at"),
                "datasource": row.get("datasource"),
                "table_name": row.get("table_name"),
                "dq_score": row.get("dq_score"),
                "connection_id": row.get("connection_id"),
                "metadata": loads_json(row.get("metadata_json")),
                "failed_count": int(row.get("failed_count") or 0),
            })
        return out

    def get_latest_failures(self, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(int(limit), 500))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        sql = f"""
            SELECT
                tr.{quote_identifier('execution_id')},
                tr.{quote_identifier('execution_ts')} AS ts,
                tr.{quote_identifier('datasource')},
                tr.{quote_identifier('table_name')},
                rr.{quote_identifier('rule_id')},
                rr.{quote_identifier('status')},
                rr.{quote_identifier('expectation')},
                rr.{quote_identifier('unexpected_count')},
                rr.{quote_identifier('total_count')},
                rr.{quote_identifier('details_json')},
                tr.{quote_identifier('connection_id')}
            FROM {rules_fqn} rr
            INNER JOIN {runs_fqn} tr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND rr.{quote_identifier('status')} IN ({failed_sql})
            ORDER BY tr.{quote_identifier('execution_ts')} DESC
            LIMIT ?
        """
        rows = self.runtime.client.fetch_all(sql, (self.runtime.connection_id, lim))
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["details"] = loads_json(d.pop("details_json", None))
            out.append(d)
        return out

    def get_global_rule_trends(self, days: int = 7) -> list[dict[str, Any]]:
        cutoff = _utc_now() - timedelta(days=max(0, int(days)))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        pass_sql = self._pass_status_sql()
        failed_sql = self._failed_status_sql()
        sql = f"""
            SELECT
                DATE(tr.{quote_identifier('execution_ts')}) AS date,
                SUM(CASE WHEN rr.{quote_identifier('status')} IN ({pass_sql}) THEN 1 ELSE 0 END) AS passed,
                SUM(CASE WHEN rr.{quote_identifier('status')} IN ({failed_sql}) THEN 1 ELSE 0 END) AS failed
            FROM {rules_fqn} rr
            INNER JOIN {runs_fqn} tr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND tr.{quote_identifier('execution_ts')} >= ?
            GROUP BY DATE(tr.{quote_identifier('execution_ts')})
            ORDER BY date
        """
        rows = self.runtime.client.fetch_all(sql, (self.runtime.connection_id, cutoff.isoformat()))
        data_by_date = {str(r["date"]): r for r in rows}
        out: list[dict[str, Any]] = []
        now_date = _utc_now().date()
        for i in range(days + 1):
            d_str = (now_date - timedelta(days=days - i)).isoformat()
            if d_str in data_by_date:
                row = data_by_date[d_str]
                failed = int(row.get("failed") or 0)
                out.append({
                    "date": d_str,
                    "timestamp": d_str,
                    "passed": int(row.get("passed") or 0),
                    "failed": failed,
                    "fail_count": failed,
                })
            else:
                out.append({"date": d_str, "timestamp": d_str, "passed": 0, "failed": 0, "fail_count": 0})
        return out

    def get_total_failures_window(self, days: int = 7) -> int:
        cutoff = _utc_now() - timedelta(days=max(1, int(days)))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        sql = f"""
            SELECT COUNT(*) AS cnt
            FROM {rules_fqn} rr
            INNER JOIN {runs_fqn} tr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND tr.{quote_identifier('execution_ts')} >= ?
              AND rr.{quote_identifier('status')} IN ({failed_sql})
        """
        row = self.runtime.client.fetch_one(sql, (self.runtime.connection_id, cutoff.isoformat()))
        return int((row or {}).get("cnt") or 0)

    def get_last_failure_at(self, datasource: str, table_name: str) -> str | None:
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        row = self.runtime.client.fetch_one(
            f"""
            SELECT MAX(tr.{quote_identifier('execution_ts')}) AS last_ts
            FROM {runs_fqn} tr
            INNER JOIN {rules_fqn} rr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND LOWER(tr.{quote_identifier('datasource')}) = LOWER(?)
              AND (
                LOWER(tr.{quote_identifier('table_name')}) = LOWER(?)
                OR LOWER(tr.{quote_identifier('table_name')}) LIKE CONCAT('%', LOWER(?), '%')
              )
              AND rr.{quote_identifier('status')} IN ({failed_sql})
            """,
            (self.runtime.connection_id, datasource, table_name, table_name),
        )
        ts = (row or {}).get("last_ts")
        if ts is None:
            return None
        if hasattr(ts, "isoformat"):
            dt = ts if getattr(ts, "tzinfo", None) else ts.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return str(ts)

    def get_table_failure_window_stats(
        self,
        *,
        datasource: str,
        table_name: str,
    ) -> dict[str, Any]:
        return {
            "fail_count_24h_window": self.count_rule_failures(
                datasource=datasource, table_name=table_name, hours=24
            ),
            "fail_count_7d": self.count_rule_failures(
                datasource=datasource, table_name=table_name, hours=168
            ),
            "fail_count_30d": self.count_rule_failures(
                datasource=datasource, table_name=table_name, hours=720
            ),
            "last_failure_at": self.get_last_failure_at(datasource, table_name),
        }

    def count_rule_failures(
        self,
        *,
        datasource: str,
        table_name: str,
        hours: int = 24,
    ) -> int:
        cutoff = _utc_now() - timedelta(hours=max(0, int(hours)))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        sql = f"""
            SELECT COUNT(*) AS cnt
            FROM {rules_fqn} rr
            INNER JOIN {runs_fqn} tr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
              AND LOWER(tr.{quote_identifier('datasource')}) = LOWER(?)
              AND (
                LOWER(tr.{quote_identifier('table_name')}) = LOWER(?)
                OR LOWER(tr.{quote_identifier('table_name')}) LIKE CONCAT('%', LOWER(?), '%')
              )
              AND tr.{quote_identifier('execution_ts')} >= ?
              AND rr.{quote_identifier('status')} IN ({failed_sql})
        """
        row = self.runtime.client.fetch_one(
            sql,
            (self.runtime.connection_id, datasource, table_name, table_name, cutoff.isoformat()),
        )
        return int((row or {}).get("cnt") or 0)

    def get_latest_table_stats(self, datasource: str, table_name: str) -> dict[str, Any]:
        runs_fqn = self._fqn("results", "table_runs")
        latest = self.runtime.client.fetch_one(
            f"""
            SELECT {quote_identifier('execution_id')}, {quote_identifier('execution_ts')}
            FROM {runs_fqn}
            WHERE {quote_identifier('connection_id')} = ?
              AND LOWER({quote_identifier('datasource')}) = LOWER(?)
              AND (
                LOWER({quote_identifier('table_name')}) = LOWER(?)
                OR LOWER({quote_identifier('table_name')}) LIKE CONCAT('%', LOWER(?), '%')
              )
            ORDER BY {quote_identifier('execution_ts')} DESC
            LIMIT 1
            """,
            (self.runtime.connection_id, datasource, table_name, table_name),
        )
        if not latest:
            return {"passed": 0, "failed": 0, "skipped": 0, "last_run": None}
        exec_id = latest["execution_id"]
        rules_fqn = self._fqn("results", "rule_results")
        pass_sql = self._pass_status_sql()
        failed_sql = self._failed_status_sql()
        stats = self.runtime.client.fetch_one(
            f"""
            SELECT
                SUM(CASE WHEN {quote_identifier('status')} IN ({pass_sql}) THEN 1 ELSE 0 END) AS passed,
                SUM(CASE WHEN {quote_identifier('status')} IN ({failed_sql}) THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN UPPER({quote_identifier('status')}) IN ('SKIPPED', 'RULESTATUS.SKIPPED') THEN 1 ELSE 0 END) AS skipped
            FROM {rules_fqn}
            WHERE {quote_identifier('execution_id')} = ?
            """,
            (exec_id,),
        )
        ts = latest.get("execution_ts")
        return {
            "passed": int((stats or {}).get("passed") or 0),
            "failed": int((stats or {}).get("failed") or 0),
            "skipped": int((stats or {}).get("skipped") or 0),
            "last_run": ts.isoformat() if hasattr(ts, "isoformat") else str(ts) if ts else None,
        }

    def get_table_failure_streak(self, datasource: str, table_name: str) -> int:
        runs_fqn = self._fqn("results", "table_runs")
        rows = self.runtime.client.fetch_all(
            f"""
            SELECT {quote_identifier('dq_score')}
            FROM {runs_fqn}
            WHERE {quote_identifier('connection_id')} = ?
              AND LOWER({quote_identifier('datasource')}) = LOWER(?)
              AND (
                LOWER({quote_identifier('table_name')}) = LOWER(?)
                OR LOWER({quote_identifier('table_name')}) LIKE CONCAT('%', LOWER(?), '%')
              )
            ORDER BY {quote_identifier('execution_ts')} DESC
            LIMIT 30
            """,
            (self.runtime.connection_id, datasource, table_name, table_name),
        )
        streak = 0
        for row in rows:
            score = row.get("dq_score")
            if score is not None and float(score) < 100:
                streak += 1
            else:
                break
        return streak

    def _count_failures_24h(self, datasource: str, table_name: str) -> int:
        return self.count_rule_failures(datasource=datasource, table_name=table_name, hours=24)

    def list_failing_tables_latest_run_in_window(
        self,
        *,
        hours: int = 24,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        cutoff = _utc_now() - timedelta(hours=max(1, int(hours)))
        lim = max(1, min(int(limit), 500))
        runs_fqn = self._fqn("results", "table_runs")
        rules_fqn = self._fqn("results", "rule_results")
        failed_sql = self._failed_status_sql()
        sql = f"""
            WITH latest AS (
                SELECT
                    {quote_identifier('datasource')},
                    {quote_identifier('table_name')},
                    {quote_identifier('connection_id')},
                    MAX({quote_identifier('execution_ts')}) AS max_ts
                FROM {runs_fqn}
                WHERE {quote_identifier('connection_id')} = ?
                  AND {quote_identifier('execution_ts')} >= ?
                GROUP BY
                    {quote_identifier('datasource')},
                    {quote_identifier('table_name')},
                    {quote_identifier('connection_id')}
            )
            SELECT
                tr.{quote_identifier('execution_id')},
                tr.{quote_identifier('execution_ts')} AS ts,
                tr.{quote_identifier('datasource')},
                tr.{quote_identifier('table_name')},
                tr.{quote_identifier('connection_id')},
                tr.{quote_identifier('dq_score')},
                SUM(CASE WHEN rr.{quote_identifier('status')} IN ({failed_sql}) THEN 1 ELSE 0 END) AS rules_failed,
                COUNT(rr.{quote_identifier('rule_id')}) AS rules_total
            FROM {runs_fqn} tr
            INNER JOIN latest lat
                ON LOWER(tr.{quote_identifier('datasource')}) = LOWER(lat.{quote_identifier('datasource')})
                AND tr.{quote_identifier('table_name')} = lat.{quote_identifier('table_name')}
                AND COALESCE(tr.{quote_identifier('connection_id')}, '') = COALESCE(lat.{quote_identifier('connection_id')}, '')
                AND tr.{quote_identifier('execution_ts')} = lat.max_ts
            INNER JOIN {rules_fqn} rr
                ON rr.{quote_identifier('execution_id')} = tr.{quote_identifier('execution_id')}
            WHERE tr.{quote_identifier('connection_id')} = ?
            GROUP BY
                tr.{quote_identifier('execution_id')},
                tr.{quote_identifier('execution_ts')},
                tr.{quote_identifier('datasource')},
                tr.{quote_identifier('table_name')},
                tr.{quote_identifier('connection_id')},
                tr.{quote_identifier('dq_score')}
            HAVING SUM(CASE WHEN rr.{quote_identifier('status')} IN ({failed_sql}) THEN 1 ELSE 0 END) > 0
            ORDER BY rules_failed DESC, tr.{quote_identifier('execution_ts')} DESC
            LIMIT ?
        """
        rows = self.runtime.client.fetch_all(
            sql,
            (self.runtime.connection_id, cutoff.isoformat(), self.runtime.connection_id, lim),
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            ts = r.get("ts")
            ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None)
            failed = int(r.get("rules_failed") or 0)
            total = int(r.get("rules_total") or 0)
            out.append({
                "datasource": str(r.get("datasource") or "").lower(),
                "table_name": r.get("table_name"),
                "connection_id": r.get("connection_id"),
                "latest_execution_id": r.get("execution_id"),
                "latest_ts": ts_iso,
                "last_failure_at": ts_iso if failed > 0 else None,
                "fail_count_24h": failed,
                "rules_failed": failed,
                "rules_total": total,
                "latest_dq_score": r.get("dq_score"),
                "failure_rate": round(failed / max(1, total), 4) if total else None,
            })
        return out

    def fetch_run_details(self, run_id: str, *, rule_id: str | None = None) -> dict[str, Any] | None:
        fqn = self._fqn("results", "execution_events")
        if rule_id:
            rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn} WHERE {quote_identifier('run_id')} = ? "
                f"AND {quote_identifier('rule_id')} = ? "
                f"ORDER BY {quote_identifier('event_timestamp')} DESC LIMIT 1",
                (run_id, rule_id),
            )
        else:
            rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn} WHERE {quote_identifier('run_id')} = ? "
                f"ORDER BY {quote_identifier('event_timestamp')} DESC LIMIT 1",
                (run_id,),
            )
        if rows:
            row = rows[0]
            doc = loads_json(row.get("document_json"))
            if doc:
                if not doc.get("run_id"):
                    doc["run_id"] = run_id
                if not doc.get("rule_id"):
                    doc["rule_id"] = row.get("rule_id")
                doc["status"] = _resolve_event_status(row, doc)
                if doc.get("rows_checked") is None and doc.get("total_count") is not None:
                    doc["rows_checked"] = doc["total_count"]
                if doc.get("rows_failed") is None and doc.get("unexpected_count") is not None:
                    doc["rows_failed"] = doc["unexpected_count"]
                if doc.get("rows_passed") is None:
                    total = doc.get("rows_checked")
                    failed = doc.get("rows_failed")
                    if total is not None and failed is not None:
                        doc["rows_passed"] = max(int(total) - int(failed), 0)
                return doc
        fqn_results = self._fqn("results", "rule_results")
        if rule_id:
            result_rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn_results} WHERE {quote_identifier('execution_id')} = ? "
                f"AND {quote_identifier('rule_id')} = ? "
                f"ORDER BY {quote_identifier('execution_ts')} DESC LIMIT 1",
                (run_id, rule_id),
            )
        else:
            result_rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn_results} WHERE {quote_identifier('execution_id')} = ? "
                f"ORDER BY {quote_identifier('execution_ts')} DESC LIMIT 1",
                (run_id,),
            )
        if result_rows:
            rec = self._row_to_result_dict(result_rows[0])
            total = rec.get("total_count")
            failed = rec.get("unexpected_count")
            passed = (int(total) - int(failed)) if total is not None and failed is not None else None
            return {
                "run_id": run_id,
                "rule_id": rec.get("rule_id"),
                "table_name": rec.get("table_name"),
                "status": "success" if str(rec.get("status")).upper() == "PASS" else "failed",
                "start_time": rec.get("execution_ts"),
                "end_time": rec.get("execution_ts"),
                "duration_seconds": (rec.get("execution_duration_ms") or 0) / 1000.0,
                "rows_checked": total,
                "rows_failed": failed,
                "rows_passed": passed,
                "expectation_type": rec.get("expectation"),
                "explanation": rec.get("explanation"),
                "warehouse_type": rec.get("datasource"),
                "run_as": "system",
                "launch_type": "manual",
            }
        return None

    def save_table_run(
        self,
        result: TableRunResult,
        *,
        datasource: str,
        connection_id: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        execution_status: str = "SUCCESS",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        exec_id = str(result.execution_id)
        ts = result.execution_ts if result.execution_ts.tzinfo else result.execution_ts.replace(tzinfo=timezone.utc)
        started = started_at or ts
        completed = completed_at or ts
        duration_ms = max(0.0, (completed - started).total_seconds() * 1000.0)
        catalog_name, schema_name, _leaf = parse_table_fqn(result.table_name)
        rule_results = list(result.rule_results or [])
        failed = sum(1 for rr in rule_results if str(getattr(rr, "status", "")).upper() in {"FAIL", "ERROR"})
        passed = sum(1 for rr in rule_results if str(getattr(rr, "status", "")).upper() == "PASS")
        total = len(rule_results)
        document = {
            "run_id": exec_id,
            "execution_id": exec_id,
            "datasource": datasource,
            "table_name": result.table_name,
            "connection_id": connection_id or self.runtime.connection_id,
            "dq_score": float(result.dq_score),
            "rule_results_count": total,
        }
        if metadata:
            document.update(metadata)
        row = {
            "run_id": exec_id,
            "execution_id": exec_id,
            "connection_id": connection_id or self.runtime.connection_id,
            "datasource": datasource,
            "catalog_name": catalog_name,
            "schema_name": schema_name,
            "table_name": result.table_name,
            "execution_status": execution_status,
            "total_rules": total,
            "passed_rules": passed,
            "failed_rules": failed,
            "dq_score": float(result.dq_score),
            "started_at": started.isoformat(),
            "completed_at": completed.isoformat(),
            "execution_duration_ms": duration_ms,
            "execution_ts": ts.isoformat(),
            "run_date": ts.date().isoformat(),
            "metadata_json": dumps_json(metadata or {}),
            "document_json": dumps_json(document),
        }
        self._merge_row("results", "table_runs", "run_id", row)
        self.save_score_history(
            datasource=datasource,
            table_name=result.table_name,
            execution_id=exec_id,
            dq_score=float(result.dq_score),
            recorded_at=ts,
        )
        metrics: dict[str, float | int] = {}
        for field in ("table_score",):
            val = getattr(result, field, None)
            if val is not None:
                metrics[field] = float(val)

        def _flatten_numeric_metrics(prefix: str, data: dict[str, Any]) -> None:
            for k, v in data.items():
                if v is None:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    metrics[f"{prefix}.{k}"] = float(v)
                elif isinstance(v, dict):
                    for nk, nv in v.items():
                        if isinstance(nv, (int, float)) and not isinstance(nv, bool):
                            metrics[f"{prefix}.{k}.{nk}"] = float(nv)

        for field in ("metric_scores", "severity_scores", "score_denominators"):
            val = getattr(result, field, None)
            if isinstance(val, dict):
                _flatten_numeric_metrics(field, val)
        if metadata:
            for k, v in metadata.items():
                if isinstance(v, (int, float)):
                    metrics[f"meta.{k}"] = float(v)
        self.save_execution_metrics(exec_id, metrics, recorded_at=completed)
        fail_24h = self._count_failures_24h(datasource, result.table_name)
        self.refresh_table_summary(
            datasource=datasource,
            table_name=result.table_name,
            latest_execution_id=exec_id,
            latest_ts=completed,
            latest_dq_score=float(result.dq_score),
            failed_rules=failed,
            last_run_status=execution_status,
            fail_count_24h=fail_24h,
        )
        logger.info(
            "[DQ_PERSIST] save_table_run complete execution_id=%s table_name=%s failed_rules=%s dq_score=%s",
            exec_id,
            result.table_name,
            failed,
            float(result.dq_score),
        )

    def backfill_table_runs_from_rule_results(
        self,
        *,
        days: int = 90,
        limit: int = 500,
    ) -> dict[str, Any]:
        """Create missing table_runs rows from grouped rule_results (repair historical gap)."""
        cutoff = _utc_now() - timedelta(days=max(1, int(days)))
        lim = max(1, min(int(limit), 2000))
        rules_fqn = self._fqn("results", "rule_results")
        runs_fqn = self._fqn("results", "table_runs")
        failed_sql = self._failed_status_sql()
        pass_sql = self._pass_status_sql()
        sql = f"""
            SELECT
                rr.{quote_identifier('execution_id')} AS execution_id,
                rr.{quote_identifier('datasource')} AS datasource,
                rr.{quote_identifier('table_name')} AS table_name,
                MAX(rr.{quote_identifier('execution_ts')}) AS execution_ts,
                SUM(CASE WHEN rr.{quote_identifier('status')} IN ({failed_sql}) THEN 1 ELSE 0 END) AS failed_rules,
                SUM(CASE WHEN rr.{quote_identifier('status')} IN ({pass_sql}) THEN 1 ELSE 0 END) AS passed_rules,
                COUNT(*) AS total_rules
            FROM {rules_fqn} rr
            LEFT JOIN {runs_fqn} tr
                ON tr.{quote_identifier('execution_id')} = rr.{quote_identifier('execution_id')}
            WHERE rr.{quote_identifier('connection_id')} = ?
              AND rr.{quote_identifier('execution_ts')} >= ?
              AND tr.{quote_identifier('execution_id')} IS NULL
            GROUP BY
                rr.{quote_identifier('execution_id')},
                rr.{quote_identifier('datasource')},
                rr.{quote_identifier('table_name')}
            ORDER BY execution_ts DESC
            LIMIT ?
        """
        rows = self.runtime.client.fetch_all(
            sql,
            (self.runtime.connection_id, cutoff.isoformat(), lim),
        )
        inserted = 0
        for row in rows or []:
            exec_id = str(row.get("execution_id") or "")
            if not exec_id:
                continue
            ds = str(row.get("datasource") or "databricks")
            tn = str(row.get("table_name") or "")
            ts = _to_dt(row.get("execution_ts"))
            failed = int(row.get("failed_rules") or 0)
            passed = int(row.get("passed_rules") or 0)
            total = int(row.get("total_rules") or 0)
            dq_score = round(max(0.0, 100.0 - (failed / max(1, total)) * 100.0), 2)
            status = "FAILED" if failed > 0 else "SUCCESS"
            catalog_name, schema_name, _leaf = parse_table_fqn(tn)
            document = {
                "run_id": exec_id,
                "execution_id": exec_id,
                "datasource": ds,
                "table_name": tn,
                "connection_id": self.runtime.connection_id,
                "dq_score": dq_score,
                "rule_results_count": total,
                "backfilled_from_rule_results": True,
            }
            merge_row = {
                "run_id": exec_id,
                "execution_id": exec_id,
                "connection_id": self.runtime.connection_id,
                "datasource": ds,
                "catalog_name": catalog_name,
                "schema_name": schema_name,
                "table_name": tn,
                "execution_status": status,
                "total_rules": total,
                "passed_rules": passed,
                "failed_rules": failed,
                "dq_score": dq_score,
                "started_at": ts.isoformat(),
                "completed_at": ts.isoformat(),
                "execution_duration_ms": 0.0,
                "execution_ts": ts.isoformat(),
                "run_date": ts.date().isoformat(),
                "metadata_json": dumps_json({"backfilled_from_rule_results": True}),
                "document_json": dumps_json(document),
            }
            self._merge_row("results", "table_runs", "run_id", merge_row)
            inserted += 1
            logger.info(
                "[DQ_PERSIST] backfill table_runs execution_id=%s table_name=%s failed_rules=%s",
                exec_id,
                tn,
                failed,
            )
        return {
            "connection_id": self.runtime.connection_id,
            "catalog": self.runtime.catalog_name,
            "candidates": len(rows or []),
            "inserted": inserted,
        }

    def save_failed_samples(
        self,
        execution_id: str,
        rule_id: str,
        rows: list[dict[str, Any]],
        *,
        table_name: str,
        result_id: str | None = None,
        artifact_uri: str | None = None,
    ) -> None:
        if not rows:
            return
        result_key = result_id or _result_doc_id(execution_id, rule_id)
        now = _utc_now().isoformat()
        for idx, record in enumerate(rows[:50]):
            sample_id = f"{result_key}::sample::{idx}"
            row = {
                "sample_id": sample_id,
                "result_id": result_key,
                "run_id": execution_id,
                "execution_id": execution_id,
                "rule_id": rule_id,
                "connection_id": self.runtime.connection_id,
                "table_name": table_name,
                "failed_record_json": dumps_json(record),
                "artifact_uri": artifact_uri,
                "created_at": now,
                "document_json": dumps_json({"record": record}),
            }
            self._merge_row("results", "failed_samples", "sample_id", row)

    def read_failed_samples(self, execution_id: str, rule_id: str) -> list[dict[str, Any]]:
        fqn = self._fqn("results", "failed_samples")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('execution_id')} = ? "
            f"AND {quote_identifier('rule_id')} = ? "
            f"ORDER BY {quote_identifier('sample_id')} ASC",
            (execution_id, rule_id),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            payload = loads_json(row.get("failed_record_json"))
            if payload:
                out.append(payload)
            else:
                doc = loads_json(row.get("document_json"))
                if doc.get("record"):
                    out.append(doc["record"])
        return out

    def refresh_table_summary(
        self,
        *,
        datasource: str,
        table_name: str,
        latest_execution_id: str,
        latest_ts: datetime,
        latest_dq_score: float,
        failed_rules: int,
        last_run_status: str,
        fail_count_24h: int | None = None,
        last_failure_at: str | None = None,
        fail_count_24h_window: int | None = None,
        fail_count_7d: int | None = None,
        fail_count_30d: int | None = None,
        anomaly_open_count: int = 0,
        incident_count: int = 0,
        trend_7d: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        doc_id = _summary_doc_id(datasource, table_name, self.runtime.connection_id)
        ts_iso = latest_ts.isoformat()
        document: dict[str, Any] = {
            "doc_id": doc_id,
            "datasource": datasource.lower(),
            "table_name": table_name,
            "connection_id": self.runtime.connection_id,
            "latest_execution_id": latest_execution_id,
            "latest_ts": ts_iso,
            "latest_dq_score": latest_dq_score,
            "fail_count_24h": fail_count_24h if fail_count_24h is not None else failed_rules,
            "last_failure_at": last_failure_at,
            "fail_count_24h_window": fail_count_24h_window,
            "fail_count_7d": fail_count_7d,
            "fail_count_30d": fail_count_30d,
            "anomaly_open_count": anomaly_open_count,
            "trend_7d": trend_7d,
        }
        row = {
            "doc_id": doc_id,
            "connection_id": self.runtime.connection_id,
            "datasource": datasource.lower(),
            "table_name": table_name,
            "latest_execution_id": latest_execution_id,
            "latest_score": latest_dq_score,
            "latest_dq_score": latest_dq_score,
            "last_run_status": last_run_status,
            "last_run_time": ts_iso,
            "latest_ts": ts_iso,
            "failed_rules": int(failed_rules),
            "fail_count_24h": int(fail_count_24h if fail_count_24h is not None else failed_rules),
            "incident_count": int(incident_count),
            "anomaly_open_count": int(anomaly_open_count),
            "updated_at": _utc_now().isoformat(),
            "document_json": dumps_json(document),
        }
        self._merge_row("results", "table_summaries", "doc_id", row)
        from app.services.cache.metadata import WriteEvent, get_metadata_cache_service, on_write

        on_write(
            WriteEvent.EXECUTION_PERSIST,
            get_metadata_cache_service(),
            connection_id=self.runtime.connection_id,
            table_name=table_name,
        )
        return {"doc_id": doc_id, "updated_at": row["updated_at"]}

    def get_summary(self, datasource: str, table_name: str) -> dict[str, Any] | None:
        from app.services.cache.metadata import get_metadata_cache_service, keys

        cache_key = keys.execution_summary(self.runtime.connection_id, table_name)

        def _load() -> dict[str, Any] | None:
            return self._get_summary_uncached(datasource, table_name)

        return get_metadata_cache_service().get_or_load(
            cache_key, namespace="execution_summary", loader=_load
        )

    def _get_summary_uncached(self, datasource: str, table_name: str) -> dict[str, Any] | None:
        fqn = self._fqn("results", "table_summaries")
        doc_id = _summary_doc_id(datasource, table_name, self.runtime.connection_id)
        row = self.runtime.client.fetch_one(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('doc_id')} = ? LIMIT 1",
            (doc_id,),
        )
        return self._parse_summary_row(row) if row else None

    def list_summaries(
        self,
        datasource: str | None = None,
        *,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        fqn = self._fqn("results", "table_summaries")
        if datasource:
            rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
                f"AND {quote_identifier('datasource')} = ? "
                f"ORDER BY {quote_identifier('updated_at')} DESC LIMIT ?",
                (self.runtime.connection_id, datasource.lower(), max(1, int(limit))),
            )
        else:
            rows = self.runtime.client.fetch_all(
                f"SELECT * FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
                f"ORDER BY {quote_identifier('updated_at')} DESC LIMIT ?",
                (self.runtime.connection_id, max(1, int(limit))),
            )
        return [self._parse_summary_row(row) for row in rows if row]

    def _parse_summary_row(self, row: dict[str, Any]) -> dict[str, Any]:
        doc = loads_json(row.get("document_json"))
        return {
            "datasource": row.get("datasource") or doc.get("datasource") or "unknown",
            "table_name": row.get("table_name") or doc.get("table_name") or "unknown_table",
            "connection_id": row.get("connection_id") or self.runtime.connection_id,
            "latest_execution_id": row.get("latest_execution_id"),
            "latest_ts": row.get("latest_ts") or row.get("last_run_time"),
            "latest_dq_score": row.get("latest_dq_score") or row.get("latest_score"),
            "fail_count_24h": row.get("fail_count_24h"),
            "last_failure_at": doc.get("last_failure_at"),
            "fail_count_24h_window": doc.get("fail_count_24h_window"),
            "fail_count_7d": doc.get("fail_count_7d"),
            "fail_count_30d": doc.get("fail_count_30d"),
            "anomaly_open_count": row.get("anomaly_open_count"),
            "failed_rules": row.get("failed_rules"),
            "last_run_status": row.get("last_run_status"),
            "trend_7d": doc.get("trend_7d"),
            "updated_at": row.get("updated_at"),
        }

    def read_table_runs_last_n_days(self, datasource: str, table_name: str, days: int = 7) -> list[dict[str, Any]]:
        since = (_utc_now() - timedelta(days=max(1, int(days)))).date().isoformat()
        fqn = self._fqn("results", "table_runs")
        rows = self.runtime.client.fetch_all(
            f"SELECT * FROM {fqn} WHERE {quote_identifier('connection_id')} = ? "
            f"AND {quote_identifier('datasource')} = ? "
            f"AND {quote_identifier('table_name')} = ? "
            f"AND {quote_identifier('run_date')} >= ? "
            f"ORDER BY {quote_identifier('execution_ts')} DESC",
            (self.runtime.connection_id, datasource, table_name, since),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append({
                "execution_id": row.get("execution_id") or row.get("run_id"),
                "execution_ts": row.get("execution_ts") or row.get("started_at"),
                "started_at": row.get("started_at"),
                "completed_at": row.get("completed_at"),
                "execution_duration_ms": row.get("execution_duration_ms"),
                "execution_status": row.get("execution_status"),
                "dq_score": row.get("dq_score"),
                "datasource": row.get("datasource"),
                "table_name": row.get("table_name"),
                "failed_rules": row.get("failed_rules"),
                "total_rules": row.get("total_rules"),
            })
        return out


# ---------------------------------------------------------------------------
# Multi-connection helpers (fan-out across onboarded catalogs)
# ---------------------------------------------------------------------------


def _discover_connection_ids(datasource: str = "databricks") -> list[str]:
    """Return known Databricks connection IDs (workspace-native + registered connections)."""
    ordered: list[str] = []
    seen: set[str] = set()

    if (datasource or "databricks").lower() == "databricks":
        try:
            from app.services.databricks.workspace_identity import (
                WORKSPACE_CONNECTION_ID,
                is_workspace_identity_active,
            )

            if is_workspace_identity_active():
                ordered.append(WORKSPACE_CONNECTION_ID)
                seen.add(WORKSPACE_CONNECTION_ID)
        except Exception as exc:
            logger.debug("_discover_connection_ids workspace_identity check failed: %s", exc)

    try:
        from app.providers.databricks.control_plane_store import bootstrap_list_connections

        docs = bootstrap_list_connections(datasource)
        active = [doc for doc in docs if doc.get("is_active", True)]
        inactive = [doc for doc in docs if not doc.get("is_active", True)]
        for doc in active + inactive:
            cid = str(doc.get("id") or "").strip()
            if cid and cid not in seen:
                ordered.append(cid)
                seen.add(cid)
    except Exception as exc:
        logger.debug("_discover_connection_ids control_plane_store failed: %s", exc)

    return ordered


def _connection_ids(
    connection_id: str | list[str] | None,
    *,
    datasource: str = "databricks",
) -> list[str]:
    if isinstance(connection_id, list):
        return [str(c) for c in connection_id if c]
    if connection_id and connection_id != "all":
        return [str(connection_id)]
    return _discover_connection_ids(datasource)


def _merge_sorted_rows(
    items: list[dict[str, Any]],
    *,
    sort_key: str,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    def _key(row: dict[str, Any]) -> str:
        val = row.get(sort_key)
        if isinstance(val, datetime):
            return val.isoformat()
        return str(val or "")

    items.sort(key=_key, reverse=True)
    return items[:limit] if limit else items


def find_run_across_connections(execution_id: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    for cid in _connection_ids(None):
        try:
            run, rules = DatabricksResultsRepository.for_connection(cid, "databricks").get_run(execution_id)
            if run:
                return run, rules
        except Exception as exc:
            logger.debug("find_run_across_connections connection %s: %s", cid, exc)
    return None, []


def find_run_details_across_connections(
    run_id: str,
    *,
    datasource: str = "databricks",
    rule_id: str | None = None,
) -> dict[str, Any] | None:
    for cid in _connection_ids(None, datasource=datasource):
        try:
            details = DatabricksResultsRepository.for_connection(cid, datasource).fetch_run_details(
                run_id,
                rule_id=rule_id,
            )
            if details:
                return details
        except Exception as exc:
            logger.debug("find_run_details_across_connections connection %s: %s", cid, exc)
    return None


def fetch_table_execution_history_across_connections(
    table_name: str,
    *,
    datasource: str = "databricks",
    limit: int = 30,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for cid in _connection_ids(None, datasource=datasource):
        try:
            merged.extend(
                DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name)
                .fetch_table_execution_history(table_name, limit=limit)
            )
        except Exception as exc:
            logger.debug("fetch_table_execution_history_across_connections connection %s: %s", cid, exc)
    return _merge_sorted_rows(merged, sort_key="start_time", limit=limit)


def query_table_history(
    datasource: str,
    table_name: str,
    days: int,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for cid in _connection_ids(connection_id, datasource=datasource):
        try:
            merged.extend(
                DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name)
                .get_table_history(datasource, table_name, days)
            )
        except Exception as exc:
            logger.warning("query_table_history connection %s: %s", cid, exc)
    return _merge_sorted_rows(merged, sort_key="ts")


def query_latest_failures(
    limit: int = 50,
    connection_id: str | list[str] | None = None,
) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit), 500))
    merged: list[dict[str, Any]] = []
    for cid in _connection_ids(connection_id):
        try:
            merged.extend(DatabricksResultsRepository.for_connection(cid, "databricks").get_latest_failures(lim))
        except Exception as exc:
            logger.warning("query_latest_failures connection %s: %s", cid, exc)
    return _merge_sorted_rows(merged, sort_key="ts", limit=lim)


def query_global_rule_trends(
    days: int = 7,
    connection_id: str | list[str] | None = None,
) -> list[dict[str, Any]]:
    by_date: dict[str, dict[str, int]] = {}
    for cid in _connection_ids(connection_id):
        try:
            trends = DatabricksResultsRepository.for_connection(cid, "databricks").get_global_rule_trends(days)
            for row in trends:
                d = str(row.get("date") or "")
                if not d:
                    continue
                bucket = by_date.setdefault(d, {"passed": 0, "failed": 0})
                bucket["passed"] += int(row.get("passed") or 0)
                bucket["failed"] += int(row.get("failed") or 0)
        except Exception as exc:
            logger.warning("query_global_rule_trends connection %s: %s", cid, exc)
    out: list[dict[str, Any]] = []
    now_date = _utc_now().date()
    for i in range(days + 1):
        d_str = (now_date - timedelta(days=days - i)).isoformat()
        if d_str in by_date:
            failed = by_date[d_str]["failed"]
            out.append({
                "date": d_str,
                "timestamp": d_str,
                "passed": by_date[d_str]["passed"],
                "failed": failed,
                "fail_count": failed,
            })
        else:
            out.append({"date": d_str, "timestamp": d_str, "passed": 0, "failed": 0, "fail_count": 0})
    return out


def query_total_failures_window(
    days: int = 7,
    connection_id: str | list[str] | None = None,
) -> int:
    total = 0
    for cid in _connection_ids(connection_id):
        try:
            total += DatabricksResultsRepository.for_connection(cid, "databricks").get_total_failures_window(days)
        except Exception as exc:
            logger.warning("query_total_failures_window connection %s: %s", cid, exc)
    return total


def query_count_rule_failures(
    *,
    datasource: str,
    table_name: str,
    hours: int = 24,
    connection_id: str | None = None,
) -> int:
    total = 0
    for cid in _connection_ids(connection_id, datasource=datasource):
        try:
            total += DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name).count_rule_failures(
                datasource=datasource, table_name=table_name, hours=hours
            )
        except Exception as exc:
            logger.warning("query_count_rule_failures connection %s: %s", cid, exc)
    return total


def query_latest_table_stats(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
) -> dict[str, Any]:
    best: dict[str, Any] | None = None
    best_ts = ""
    for cid in _connection_ids(connection_id, datasource=datasource):
        try:
            stats = DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name).get_latest_table_stats(
                datasource, table_name
            )
            ts = str(stats.get("last_run") or "")
            if ts >= best_ts:
                best_ts = ts
                best = stats
        except Exception as exc:
            logger.warning("query_latest_table_stats connection %s: %s", cid, exc)
    return best or {"passed": 0, "failed": 0, "skipped": 0, "last_run": None}


def query_table_failure_streak(
    datasource: str,
    table_name: str,
    connection_id: str | None = None,
) -> int:
    streak = 0
    for cid in _connection_ids(connection_id, datasource=datasource):
        try:
            streak = max(
                streak,
                DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name).get_table_failure_streak(
                    datasource, table_name
                ),
            )
        except Exception as exc:
            logger.warning("query_table_failure_streak connection %s: %s", cid, exc)
    return streak


def query_failing_tables_latest_run_in_window(
    *,
    hours: int = 24,
    connection_id: str | list[str] | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit), 500))
    merged: list[dict[str, Any]] = []
    for cid in _connection_ids(connection_id):
        try:
            merged.extend(
                DatabricksResultsRepository.for_connection(cid, "databricks").list_failing_tables_latest_run_in_window(
                    hours=hours, limit=lim
                )
            )
        except Exception as exc:
            logger.warning("query_failing_tables_latest_run_in_window connection %s: %s", cid, exc)
    return _merge_sorted_rows(merged, sort_key="latest_ts", limit=lim)


def query_score_history(
    datasource: str,
    table_name: str,
    *,
    days: int = 30,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for cid in _connection_ids(connection_id, datasource=datasource):
        try:
            merged.extend(
                DatabricksResultsRepository.for_connection(cid, datasource, table_name=table_name).read_score_history(
                    datasource, table_name, days=days
                )
            )
        except Exception as exc:
            logger.warning("query_score_history connection %s: %s", cid, exc)
    return _merge_sorted_rows(merged, sort_key="execution_ts")


def backfill_table_runs_for_connection(
    connection_id: str,
    *,
    days: int = 90,
    limit: int = 500,
) -> dict[str, Any]:
    """Backfill missing table_runs for one connection from rule_results."""
    try:
        return DatabricksResultsRepository.for_connection(connection_id, "databricks").backfill_table_runs_from_rule_results(
            days=days,
            limit=limit,
        )
    except Exception as exc:
        logger.error(
            "[DQ_PERSIST] backfill table_runs failed connection_id=%s: %s",
            connection_id,
            exc,
        )
        return {"connection_id": connection_id, "inserted": 0, "error": str(exc)}
