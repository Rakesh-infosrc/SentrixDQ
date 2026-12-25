from __future__ import annotations

import logging

from app.domain.models import DatasourceType
from app.services.sql_query_run import execute_query

logger = logging.getLogger(__name__)


class AnomalySqlExecutionError(Exception):
    """Error executing SQL for anomaly detection."""

    pass


def execute_single_value_sql(datasource: DatasourceType, sql: str, connection_id: str) -> float:
    """
    Execute SQL query and return a single numeric value.

    Uses the same execution path as the custom query run (sql_query_run.execute_query)
    so credential loading and Databricks/Snowflake connection behave identically.

    Requirements:
    - Exactly one row
    - Exactly one column
    - Value must be numeric
    - connection_id must be provided

    Raises AnomalySqlExecutionError if requirements not met.
    """
    if sql is None or (isinstance(sql, str) and not sql.strip()):
        raise AnomalySqlExecutionError("SQL query is required and must be non-empty.")
    sql = str(sql).strip()

    if not connection_id:
        raise AnomalySqlExecutionError("connection_id is required. Configure and set an active connection in the Integrations tab.")

    try:
        result = execute_query(datasource, sql, connection_id, limit=2)
    except ValueError as e:
        raise AnomalySqlExecutionError(str(e)) from e
    except Exception as e:
        logger.exception("SQL execution failed for anomaly rule")
        raise AnomalySqlExecutionError(f"SQL execution failed: {str(e)}") from e

    rows = result.get("rows") or []
    columns = result.get("columns") or []

    if len(rows) == 0:
        raise AnomalySqlExecutionError(
            "Query returned no rows. Expected exactly one row with one numeric value."
        )
    if len(rows) > 1:
        raise AnomalySqlExecutionError(
            "Query returned more than one row. Expected exactly one row with one numeric value."
        )
    if len(columns) != 1:
        raise AnomalySqlExecutionError(
            f"Query returned {len(columns)} columns. Expected exactly one column with numeric value."
        )

    row = rows[0]
    if len(row) != 1:
        raise AnomalySqlExecutionError(
            f"Query row has {len(row)} values. Expected exactly one numeric value."
        )

    value = row[0]
    if value is None:
        raise AnomalySqlExecutionError("Query returned NULL. Expected a numeric value.")

    try:
        return float(value)
    except (TypeError, ValueError) as e:
        raise AnomalySqlExecutionError(
            f"Query returned non-numeric value: {value!r}. Expected numeric value."
        ) from e
