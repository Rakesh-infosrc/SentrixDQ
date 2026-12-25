"""Resolve table column names for Suggest Rules and other server-side flows."""
from __future__ import annotations

import json
import logging
from typing import Any

from app.domain.auth_models import User
from app.domain.models import DatasourceType

logger = logging.getLogger(__name__)


def parse_table_columns_json(raw: str | None) -> list[str]:
    if not raw or not str(raw).strip():
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, list):
        return [str(x).strip() for x in parsed if str(x).strip()]
    return []


def get_table_column_names_for_user(
    *,
    datasource: str,
    table_name: str,
    connection_id: str | None,
    user: User,
    client_columns: list[str] | None = None,
) -> tuple[list[str], str | None]:
    """
    Return authoritative column names for a table.
    Prefers server metadata; falls back to client-provided list when discovery fails.
    """
    ds = (datasource or "").strip().lower()
    table = (table_name or "").strip()
    if not ds or not table:
        return [], "datasource and table_name are required"

    server_columns: list[str] = []
    discovery_error: str | None = None

    try:
        dk = DatasourceType(ds)
    except ValueError:
        return [], f"Unsupported datasource: {datasource}"

    try:
        from app.api.routes_rules import list_table_columns

        result: dict[str, Any] = list_table_columns(
            dk,
            table,
            connection_id=connection_id,
            current_user=user,
        )
        cols = result.get("columns") or []
        if isinstance(cols, list):
            server_columns = [str(c).strip() for c in cols if str(c).strip()]
        if result.get("error"):
            discovery_error = str(result.get("error"))
    except Exception as e:
        logger.warning("Table column discovery failed for suggest rules: %s", e)
        discovery_error = str(e)

    if server_columns:
        return server_columns, None

    client = [str(c).strip() for c in (client_columns or []) if str(c).strip()]
    if client:
        return client, discovery_error

    return [], discovery_error or "Could not resolve table columns"
