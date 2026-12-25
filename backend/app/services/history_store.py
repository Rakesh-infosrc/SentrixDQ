"""Platform-aware execution history facade (Databricks-only)."""

from __future__ import annotations

import logging
from typing import Any

from app.domain.history_models import RuleRunHistoryEntry

logger = logging.getLogger(__name__)


def save_history_entry(entry: RuleRunHistoryEntry) -> None:
    from app.providers.databricks.legacy.history_store import save_history_entry as dbx_save

    dbx_save(entry)


def fetch_table_history(
    table_name: str,
    connection_id: str | None = None,
    limit: int = 30,
    *,
    datasource: str | None = None,
) -> list[dict[str, Any]]:
    from app.providers.databricks.legacy.history_store import fetch_table_history as dbx_fetch

    return dbx_fetch(
        table_name,
        connection_id=connection_id,
        limit=limit,
        datasource=datasource or "databricks",
    )


def fetch_run_details(
    run_id: str,
    *,
    connection_id: str | None = None,
    datasource: str | None = None,
    rule_id: str | None = None,
) -> dict[str, Any] | None:
    from app.providers.databricks.legacy.history_store import fetch_run_details as dbx_fetch

    return dbx_fetch(
        run_id,
        connection_id=connection_id,
        datasource=datasource or "databricks",
        rule_id=rule_id,
    )
