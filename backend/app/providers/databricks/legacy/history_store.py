"""Databricks execution timeline store (results.execution_events)."""

from __future__ import annotations

from typing import Any

from app.domain.history_models import RuleRunHistoryEntry
from app.providers.databricks.results_repository import DatabricksResultsRepository


def save_history_entry(entry: RuleRunHistoryEntry) -> None:
    datasource = entry.warehouse_type or "databricks"
    repo = DatabricksResultsRepository.for_connection(
        entry.connection_id,
        datasource,
        table_name=entry.table_name,
    )
    repo.save_history_entry(entry)


def fetch_table_history(
    table_name: str,
    connection_id: str | None = None,
    limit: int = 30,
    *,
    datasource: str = "databricks",
) -> list[dict[str, Any]]:
    repo = DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)
    return repo.fetch_table_execution_history(table_name, limit=limit)


def fetch_run_details(
    run_id: str,
    *,
    connection_id: str | None = None,
    datasource: str = "databricks",
    rule_id: str | None = None,
) -> dict[str, Any] | None:
    repo = DatabricksResultsRepository.for_connection(connection_id, datasource)
    return repo.fetch_run_details(run_id, rule_id=rule_id)
