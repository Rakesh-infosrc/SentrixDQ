"""Delta persistence for Databricks Lakeview dashboard + widget catalog."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from app.providers.databricks.connection_runtime import resolve_connection_runtime
from app.providers.databricks.ddl import create_schema_statement, ensure_table
from app.providers.databricks.sql_client import quote_fqn, quote_identifier

logger = logging.getLogger(__name__)

_BI_DASHBOARDS = ("catalog", "bi_dashboards")
_BI_WIDGETS = ("catalog", "bi_dashboard_widgets")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dumps(value: Any) -> str:
    def _default(obj: Any) -> Any:
        if isinstance(obj, set):
            return sorted(obj)
        return str(obj)

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_default)


class DashboardCatalogRepository:
    """Read/write ``catalog.bi_dashboards`` and ``catalog.bi_dashboard_widgets`` per connection."""

    def __init__(self, connection_id: str, *, datasource: str = "databricks") -> None:
        runtime = resolve_connection_runtime(connection_id, datasource)
        self.connection_id = connection_id
        self.datasource = datasource
        self.catalog = runtime.catalog_name
        self.client = runtime.client
        self._dashboards_fqn = quote_fqn(self.catalog, *_BI_DASHBOARDS)
        self._widgets_fqn = quote_fqn(self.catalog, *_BI_WIDGETS)

    def ensure_tables(self) -> None:
        self.client.execute(create_schema_statement(self.catalog, "catalog"))
        ensure_table(self.client, self.catalog, *_BI_DASHBOARDS)
        ensure_table(self.client, self.catalog, *_BI_WIDGETS)

    def clear_connection_rows(self) -> None:
        self.client.execute(
            f"DELETE FROM {self._widgets_fqn} WHERE {quote_identifier('connection_id')} = ?",
            (self.connection_id,),
        )
        self.client.execute(
            f"DELETE FROM {self._dashboards_fqn} WHERE {quote_identifier('connection_id')} = ?",
            (self.connection_id,),
        )

    def insert_dashboards(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        extracted_at = _utc_now_iso()
        for row in rows:
            self.client.execute(
                f"""
                INSERT INTO {self._dashboards_fqn} (
                  connection_id, dashboard_id, dashboard_title, dashboard_url,
                  widget_count, datasource, extracted_at, document_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.connection_id,
                    row["dashboard_id"],
                    row.get("dashboard_title"),
                    row.get("dashboard_url"),
                    int(row.get("widget_count") or 0),
                    self.datasource,
                    extracted_at,
                    _dumps(row.get("document") or row),
                ),
            )
        return len(rows)

    def insert_widgets(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        extracted_at = _utc_now_iso()
        for row in rows:
            tables_used = list(row.get("tables_used") or [])
            datasets = list(row.get("datasets") or [])
            self.client.execute(
                f"""
                INSERT INTO {self._widgets_fqn} (
                  connection_id, dashboard_id, widget_id, widget_title, widget_type,
                  sql_text, tables_used, datasets, dashboard_title, dashboard_url,
                  extracted_at, document_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.connection_id,
                    row["dashboard_id"],
                    row["widget_id"],
                    row.get("widget_title"),
                    row.get("widget_type"),
                    row.get("sql_text"),
                    tables_used,
                    datasets,
                    row.get("dashboard_title"),
                    row.get("dashboard_url"),
                    extracted_at,
                    _dumps(row.get("document") or row),
                ),
            )
        return len(rows)

    def list_dashboards(self, *, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.client.fetch_all(
            f"""
            SELECT dashboard_id, dashboard_title, dashboard_url, widget_count, extracted_at
            FROM {self._dashboards_fqn}
            WHERE {quote_identifier('connection_id')} = ?
            ORDER BY dashboard_title
            LIMIT {int(limit)}
            """,
            (self.connection_id,),
        )
        return [dict(r) for r in rows]

    def list_widgets_for_table(self, table_fqn: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """Return widgets whose SQL references ``table_fqn`` (any name variant)."""
        from app.services.dashboard_lineage_service import _extract_tables_from_sql, _name_variants

        target = table_fqn.lower().strip()
        variants = set(_name_variants(target))
        rows = self.client.fetch_all(
            f"""
            SELECT dashboard_id, dashboard_title, dashboard_url, widget_id, widget_title,
                   widget_type, sql_text, tables_used, datasets, extracted_at
            FROM {self._widgets_fqn}
            WHERE {quote_identifier('connection_id')} = ?
            LIMIT {int(limit * 5)}
            """,
            (self.connection_id,),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            tables_used = row.get("tables_used") or []
            if isinstance(tables_used, str):
                try:
                    tables_used = json.loads(tables_used)
                except Exception:
                    tables_used = []
            table_set = {str(t).lower() for t in tables_used if t}
            sql_text = str(row.get("sql_text") or "")
            if not table_set and sql_text:
                table_set = _extract_tables_from_sql(sql_text)
            if table_set & variants:
                out.append(dict(row))
            elif any(v in sql_text.lower() for v in variants if v):
                out.append(dict(row))
            if len(out) >= limit:
                break
        return out

    def count_widgets(self) -> int:
        row = self.client.fetch_one(
            f"SELECT COUNT(*) AS cnt FROM {self._widgets_fqn} "
            f"WHERE {quote_identifier('connection_id')} = ?",
            (self.connection_id,),
        )
        return int((row or {}).get("cnt") or 0)
