"""
Shared SQL query execution used by:
- POST /tables/{datasource}/query/run (custom query testing)
- Anomaly rule test/run (single-value SQL execution)

Uses the same credential loading and execution path for consistency.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from app.domain.models import DatasourceType
from app.services.platform.store_factory import get_secret_store, get_connections_store

logger = logging.getLogger(__name__)


_SCALAR_AGGREGATE_RE = re.compile(
    r"\bSELECT\b[\s\S]*?\b(COUNT|SUM|AVG|MIN|MAX)\s*\(",
    re.IGNORECASE,
)


def is_scalar_aggregate_query(sql: str) -> bool:
    """
    True for ``SELECT COUNT(*) ...`` (no GROUP BY) and similar single-value aggregates.

    Databricks/Spark can push ``LIMIT`` into these scans and return min(limit, rows_scanned)
    instead of the true aggregate — never add SQL LIMIT for them.
    """
    text = (sql or "").strip()
    if not text:
        return False
    if re.search(r"\bGROUP\s+BY\b", text, re.IGNORECASE):
        return False
    return bool(_SCALAR_AGGREGATE_RE.search(text))


def apply_preview_row_limit(sql: str, limit: int) -> str:
    """
    Cap rows returned for UI preview without breaking aggregates.

    - Scalar aggregates (``COUNT(*)``, etc.): no SQL ``LIMIT``; connector ``fetchmany`` only.
    - Other SELECTs: wrap in a subquery so ``LIMIT`` caps preview rows, not the scan.
    """
    inner = (sql or "").strip().rstrip(";")
    if not inner:
        return inner
    if re.search(r"\bLIMIT\b", inner, re.IGNORECASE):
        return inner
    if is_scalar_aggregate_query(inner):
        return inner
    lim = max(1, int(limit))
    return f"SELECT * FROM ({inner}) AS _dsentinel_preview LIMIT {lim}"


def sanitize_sql(sql: str, datasource: DatasourceType) -> str:
    """
    Sanitize SQL query:
    1. Strip whitespace and trailing semicolons.
    2. For Databricks, automatically apply backticks to 3-part names (cat.sch.tab) if missing.
    """
    sql = (sql or "").strip().rstrip(";")
    if not sql:
        return ""

    if datasource in (DatasourceType.databricks, DatasourceType.bigquery):
        # Regex to find 3-part names: catalog.schema.table (or project.dataset.table)
        def replace_qualified(match):
            c, s, t = match.groups()
            return f"`{c}`.`{s}`.`{t}`"

        pattern = r"(?<![`'\"\.])\b([a-zA-Z0-9_-]+)\.([a-zA-Z0-9_-]+)\.([a-zA-Z0-9_-]+)\b(?![`'\"\.])"
        sql = re.sub(pattern, replace_qualified, sql)

    return sql


def validate_sql_scope(sql: str, datasource: DatasourceType, connection_id: str) -> None:
    """
    Verify that the SQL query only touches tables within the connection's scope.
    Raises ValueError if unauthorized access is detected.
    """
    conn = get_connections_store().get_connection(datasource.value, connection_id)
    if not conn:
        return

    scope_enabled = conn.get("scope_enabled", True)
    if not scope_enabled:
        return

    # Use lowercase sets for case-insensitive matching
    allowed_dbs = {d.lower() for d in (conn.get("allowed_databases") or [])}
    allowed_schemas = {s.lower() for s in (conn.get("allowed_schemas") or [])}

    # If no scope is defined, assume everything is allowed
    if not allowed_dbs and not allowed_schemas:
        return

    # Improved regex strategy: only match identifiers after table-introducing keywords.
    # Group 1 is the keyword, Group 2 is the qualified identifier.
    # Handles optional backticks around parts: `cat`.`sch`.`tab`
    pattern = r"(?i)\b(FROM|JOIN|UPDATE|INTO|TABLE)\s+((?:[`'\"?][a-zA-Z0-9_-]+[`'\"?]\.)*[`'\"?][a-zA-Z0-9_-]+[`'\"?])"
    matches = re.finditer(pattern, sql)

    detected_unauthorized = []

    for match in matches:
        full_match = match.group(2).replace("`", "").replace("\"", "").replace("'", "").lower()
        parts = full_match.split(".")
        
        # Filter out common SQL keywords that might be caught by regex (e.g. system.table)
        # but also avoid false positives like COUNT(*) or expressions
        if len(parts) < 2:
            continue
            
        p1 = parts[0]
        p2 = parts[1]
        
        # Check if it's 3+ parts (db.sch.tab...)
        if len(parts) >= 3:
            db, sch = p1, p2
            schema_key = f"{db}.{sch}"
            
            # If DB is allowed, we generally allow its schemas unless schemas are strictly enumerated
            db_allowed = not allowed_dbs or db in allowed_dbs
            sch_allowed = not allowed_schemas or sch in allowed_schemas or schema_key in allowed_schemas
            
            if not db_allowed:
                detected_unauthorized.append(f"Database '{db}'")
            elif allowed_schemas and not sch_allowed:
                detected_unauthorized.append(f"Schema '{schema_key}'")
        else:
            # 2rd level: sch.tab or db.sch
            is_allowed = False
            if not allowed_dbs and not allowed_schemas:
                is_allowed = True
            else:
                if allowed_dbs and p1 in allowed_dbs:
                    is_allowed = True
                if not is_allowed and allowed_schemas:
                    if p1 in allowed_schemas or p2 in allowed_schemas or full_match in allowed_schemas:
                        is_allowed = True
            
            if not is_allowed:
                detected_unauthorized.append(f"'{full_match}'")

    if detected_unauthorized:
        unauth_str = ", ".join(set(detected_unauthorized))
        raise ValueError(
            f"Access denied to {unauth_str}. Please check the 'Scope' settings in your Connection (Integrations tab) and ensure the used Database/Schema is allowed."
        )


def execute_query(
    datasource: DatasourceType,
    sql: str,
    connection_id: str,
    limit: int = 100,
) -> dict[str, Any]:
    """
    Execute a SQL query and return columns + rows.
    Requires connection_id to be provided.
    """
    if not connection_id:
        raise ValueError("connection_id is required. Configure and set an active connection in the Integrations tab.")

    # Enforce connection scoping BEFORE sanitization
    # This ensures we see raw identifiers before backticks are added.
    validate_sql_scope(sql, datasource, connection_id)

    # zero-trust SQL safety validation before execution
    from app.services.sql_validator import SQLSafetyValidator
    validation = SQLSafetyValidator.validate(sql)
    if validation["status"] == "rejected":
        # Raise as ValueError so it's caught as a business error in the UI
        raise ValueError(validation["reason"])

    if not sql:
        raise ValueError("SQL query is required and must be non-empty.")

    creds = get_secret_store().load_secret(datasource.value, connection_id)
    if not creds:
        raise ValueError(
            f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."
        )

    if datasource == DatasourceType.databricks:
        return _execute_databricks_query(creds, sql, limit)
    if datasource == DatasourceType.snowflake:
        return _execute_snowflake_query(creds, sql, limit)
    if datasource == DatasourceType.bigquery:
        return _execute_bigquery_query(creds, sql, limit)
    raise ValueError(f"Unsupported datasource: {datasource.value}")


def _execute_databricks_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against Databricks. Same logic as routes_rules.run_sql_query."""
    try:
        from databricks import sql as dbsql  # type: ignore
    except ImportError:
        raise RuntimeError(
            "Databricks SQL connector not installed. Install with: pip install databricks-sql-connector"
        )

    from app.services.integrations.databricks import normalize_databricks_payload

    p = normalize_databricks_payload(creds)

    required = ["server_hostname", "http_path", "access_token"]
    missing = [k for k in required if not p.get(k)]
    if missing:
        raise ValueError(f"Missing required Databricks credentials: {', '.join(missing)}")

    # Validate that all required fields are non-empty strings (connector fails with None/empty)
    server_hostname = p.get("server_hostname", "").strip() if p.get("server_hostname") else ""
    http_path = p.get("http_path", "").strip() if p.get("http_path") else ""
    access_token = p.get("access_token", "").strip() if p.get("access_token") else ""

    if not server_hostname or not http_path or not access_token:
        raise ValueError(
            f"Databricks credentials must be non-empty strings. "
            f"server_hostname={'present' if server_hostname else 'missing'}, "
            f"http_path={'present' if http_path else 'missing'}, "
            f"access_token={'present' if access_token else 'missing'}"
        )

    conn = None
    try:
        conn = dbsql.connect(
            server_hostname=server_hostname,
            http_path=http_path,
            access_token=access_token,
        )
        # Validate connection is properly initialized
        if conn is None:
            raise RuntimeError("Databricks connection object is None after connect()")
    except AttributeError as e:
        if "'NoneType' object has no attribute 'request'" in str(e) or "request" in str(e):
            logger.error(
                f"Databricks connection HTTP client not initialized. "
                f"Check credentials: server_hostname={'present' if server_hostname else 'missing'}, "
                f"http_path={'present' if http_path else 'missing'}, "
                f"access_token={'present' if access_token else 'missing'}"
            )
            raise RuntimeError(
                "Databricks connection failed: HTTP client not initialized. "
                "Please verify your Databricks credentials (host, http_path, access_token) are correct."
            ) from e
        raise
    except Exception as e:
        logger.error(
            f"Failed to connect to Databricks: {e}. "
            f"server_hostname length={len(server_hostname)}, "
            f"http_path length={len(http_path)}, "
            f"access_token length={len(access_token)}"
        )
        raise RuntimeError(f"Databricks connection failed: {str(e)}") from e

    if conn is None:
        raise RuntimeError("Databricks connection object is None")

    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)

                columns = []
                if cursor.description:
                    columns = [desc[0] for desc in cursor.description]

                rows = cursor.fetchmany(limit + 1)
                truncated = len(rows) > limit
                if truncated:
                    rows = rows[:limit]

                rows_data = []
                for row in rows:
                    row_data = []
                    for val in row:
                        if val is None:
                            row_data.append(None)
                        elif isinstance(val, (int, float, str, bool)):
                            row_data.append(val)
                        else:
                            row_data.append(str(val))
                    rows_data.append(row_data)

                return {
                    "columns": columns,
                    "rows": rows_data,
                    "truncated": truncated,
                }
    except Exception as e:
        logger.exception("Databricks query execution failed")
        raise RuntimeError(f"Databricks query failed: {str(e)}") from e


def _execute_snowflake_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against Snowflake. Same logic as routes_rules.run_sql_query."""
    try:
        import snowflake.connector  # type: ignore
    except ImportError:
        raise RuntimeError(
            "Snowflake connector not installed. Install with: pip install snowflake-connector-python"
        )

    required = ["account", "user", "password"]
    missing = [k for k in required if not creds.get(k)]
    if missing:
        raise ValueError(f"Missing required Snowflake credentials: {', '.join(missing)}")

    conn_params: dict[str, Any] = {
        "account": creds["account"],
        "user": creds["user"],
        "password": creds["password"],
    }
    if creds.get("warehouse"):
        conn_params["warehouse"] = creds["warehouse"]
    if creds.get("database"):
        conn_params["database"] = creds["database"]
    if creds.get("schema"):
        conn_params["schema"] = creds["schema"]
    if creds.get("role"):
        conn_params["role"] = creds["role"]

    with snowflake.connector.connect(**conn_params) as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql)

            columns = []
            if cursor.description:
                columns = [desc[0] for desc in cursor.description]

            rows = cursor.fetchmany(limit + 1)
            truncated = len(rows) > limit
            if truncated:
                rows = rows[:limit]

            rows_data = []
            for row in rows:
                row_data = []
                for val in row:
                    if val is None:
                        row_data.append(None)
                    elif isinstance(val, (int, float, str, bool)):
                        row_data.append(val)
                    else:
                        row_data.append(str(val))
                rows_data.append(row_data)

            return {
                "columns": columns,
                "rows": rows_data,
                "truncated": truncated,
            }


def _execute_bigquery_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against BigQuery."""
    try:
        from google.cloud import bigquery
        from google.oauth2 import service_account
    except ImportError:
        raise RuntimeError(
            "Google Cloud BigQuery library not installed. Install with: pip install google-cloud-bigquery"
        )

    # Normalize credentials
    from app.services.integrations.bigquery import normalize_bigquery_payload
    p = normalize_bigquery_payload(creds)

    project_id = p.get("project_id")
    if not project_id:
        raise ValueError("Missing required BigQuery project_id.")

    try:
        client = None
        sa_json = p.get("service_account_json")

        if sa_json:
            try:
                if isinstance(sa_json, str):
                    import json
                    info = json.loads(sa_json)
                else:
                    info = sa_json
                credentials = service_account.Credentials.from_service_account_info(info)
                client = bigquery.Client(project=project_id, credentials=credentials)
            except Exception as e:
                logger.error(f"Failed to parse BigQuery Service Account JSON: {e}")
                # Fallback to ADC if parsing fails but project_id is present
                client = bigquery.Client(project=project_id)
        else:
            # Fallback to default credentials
            client = bigquery.Client(project=project_id)

        # Run the query
        job_config = bigquery.QueryJobConfig(
            maximum_bytes_billed=10**9,  # 1GB safety limit
        )
        query_job = client.query(sql, job_config=job_config)

        # Results
        results = query_job.result(max_results=limit + 1)

        columns = [field.name for field in results.schema]

        rows_iter = iter(results)
        rows_data = []
        count = 0
        truncated = False

        for row in rows_iter:
            if count >= limit:
                truncated = True
                break

            row_data = []
            for val in row.values():
                if val is None:
                    row_data.append(None)
                elif isinstance(val, (int, float, str, bool)):
                    row_data.append(val)
                else:
                    # Handle dates, timestamps, etc.
                    row_data.append(str(val))
            rows_data.append(row_data)
            count += 1

        return {
            "columns": columns,
            "rows": rows_data,
            "truncated": truncated,
        }
    except Exception as e:
        logger.error(f"BigQuery query execution error: {e}")
        raise RuntimeError(f"BigQuery query failed: {str(e)}") from e
