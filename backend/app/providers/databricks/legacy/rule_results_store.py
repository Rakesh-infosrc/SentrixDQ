"""Databricks rule execution results store (connection-scoped Delta tables)."""

from __future__ import annotations

import logging
from typing import Any

from app.providers.databricks.results_repository import DatabricksResultsRepository

logger = logging.getLogger(__name__)


def _repo(connection_id: str | None, datasource: str, *, table_name: str | None = None) -> DatabricksResultsRepository:
    return DatabricksResultsRepository.for_connection(connection_id, datasource, table_name=table_name)


def save_rule_result(r: Any) -> None:
    repo = _repo(getattr(r, "connection_id", None), r.datasource, table_name=r.table_name)
    repo.save_rule_result(r)


def fetch_latest_rule_result(
    datasource: str,
    table_name: str,
    rule_id: str,
    connection_id: str | None = None,
) -> dict[str, Any] | None:
    return _repo(connection_id, datasource, table_name=table_name).fetch_latest_rule_result(
        datasource, table_name, rule_id
    )


def fetch_all_latest_results(
    datasource: str,
    table_name: str,
    *,
    days: int = 90,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    return _repo(connection_id, datasource, table_name=table_name).fetch_all_latest_results(
        datasource, table_name, days=days
    )


def fetch_rule_history(
    datasource: str,
    table_name: str,
    rule_id: str,
    days: int = 7,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    return _repo(connection_id, datasource, table_name=table_name).fetch_rule_history(
        datasource, table_name, rule_id, days
    )


def fetch_by_execution_rule(
    execution_id: str,
    rule_id: str,
    *,
    connection_id: str | None = None,
    datasource: str | None = None,
    table_name: str | None = None,
) -> dict[str, Any] | None:
    if not connection_id:
        logger.warning("fetch_by_execution_rule missing connection_id; lookup may fail")
    return _repo(connection_id, datasource or "databricks", table_name=table_name).fetch_by_execution_rule(
        execution_id, rule_id
    )


def read_failed_samples(
    execution_id: str,
    rule_id: str,
    *,
    connection_id: str | None = None,
    datasource: str = "databricks",
    table_name: str | None = None,
) -> list[dict[str, Any]]:
    return _repo(connection_id, datasource, table_name=table_name).read_failed_samples(
        execution_id, rule_id
    )


def fetch_table_history(
    datasource: str,
    table_name: str,
    days: int = 7,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    return _repo(connection_id, datasource, table_name=table_name).fetch_table_history(
        datasource, table_name, days
    )


def fetch_recent_failures(limit: int = 50, connection_id: str | None = None) -> list[dict[str, Any]]:
    return _repo(connection_id, "databricks").fetch_recent_failures(limit)
