"""
Warehouse-native column discovery for rule-builder UX.

Uses each platform's preferred APIs (Snowflake connector + DESC / INFORMATION_SCHEMA,
BigQuery client + get_table / INFORMATION_SCHEMA) so behavior does not depend only on SQLAlchemy.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_SAFE_BQ_ID = re.compile(r"^[A-Za-z0-9_-]{1,1024}$")


def _sf_segment_dangerous(s: str) -> bool:
    return any(c in s for c in (";", "\x00", "\n", "\r", "`"))


def _sf_quote_ident(part: str) -> str:
    p = part.strip().strip('"')
    if not p:
        return '""'
    return '"' + p.replace('"', '""') + '"'


def list_snowflake_columns_native(creds: dict[str, Any], table_name: str) -> dict[str, Any] | None:
    """
    List columns using snowflake-connector: DESC TABLE, then INFORMATION_SCHEMA fallback.
    Returns dict with columns + columns_details, or None to fall through to SQLAlchemy.
    """
    try:
        import snowflake.connector  # type: ignore
    except ImportError:
        return None

    from app.services.integrations.snowflake import normalize_snowflake_payload

    p = normalize_snowflake_payload(dict(creds))
    required = ("account", "user", "password")
    if not all(p.get(k) for k in required):
        return None

    raw_parts = [x.strip().strip('"') for x in table_name.split(".") if x.strip()]
    if not raw_parts:
        return None
    for seg in raw_parts:
        if _sf_segment_dangerous(seg):
            logger.debug("Snowflake native: skip unsafe identifier segment %r", seg)
            return None

    conn_params: dict[str, Any] = {
        "account": p["account"],
        "user": p["user"],
        "password": p["password"],
    }
    for key in ("warehouse", "role"):
        if p.get(key):
            conn_params[key] = p[key]
    if p.get("database"):
        conn_params["database"] = p["database"]
    if p.get("schema"):
        conn_params["schema"] = p["schema"]

    def _rows_to_payload(rows: list[tuple[Any, ...]]) -> dict[str, Any] | None:
        details: list[dict[str, Any]] = []
        for row in rows:
            if not row or row[0] is None:
                continue
            name = str(row[0]).strip()
            if not name:
                continue
            dtype = str(row[1]).strip().lower() if len(row) > 1 else "unknown"
            details.append(
                {
                    "name": name,
                    "type": dtype,
                    "is_partition": False,
                    "is_cluster": False,
                }
            )
        if not details:
            return None
        return {
            "columns": [c["name"] for c in details],
            "columns_details": details,
        }

    try:
        with snowflake.connector.connect(**conn_params) as conn:
            with conn.cursor() as cur:
                if len(raw_parts) == 3:
                    fq = ".".join(_sf_quote_ident(x) for x in raw_parts)
                elif len(raw_parts) == 2:
                    db = (p.get("database") or "").strip()
                    if not db:
                        return None
                    fq = ".".join([_sf_quote_ident(db), _sf_quote_ident(raw_parts[0]), _sf_quote_ident(raw_parts[1])])
                else:
                    db = (p.get("database") or "").strip()
                    sch = (p.get("schema") or "").strip()
                    if not db or not sch:
                        return None
                    fq = ".".join([_sf_quote_ident(db), _sf_quote_ident(sch), _sf_quote_ident(raw_parts[0])])

                try:
                    cur.execute(f"DESC TABLE {fq}")
                    out = _rows_to_payload(list(cur.fetchall() or []))
                    if out:
                        return out
                except Exception as e:
                    logger.debug("Snowflake DESC TABLE failed for %s: %s", fq, e)

                if len(raw_parts) == 3:
                    db, sch, tbl = raw_parts
                    sql = (
                        f'SELECT column_name, data_type FROM "{db}".INFORMATION_SCHEMA.COLUMNS '
                        "WHERE LOWER(table_catalog) = LOWER(%s) AND LOWER(table_schema) = LOWER(%s) "
                        "AND LOWER(table_name) = LOWER(%s) ORDER BY ordinal_position"
                    )
                    cur.execute(sql, (db, sch, tbl))
                elif len(raw_parts) == 2:
                    db = (p.get("database") or "").strip()
                    sch, tbl = raw_parts[0], raw_parts[1]
                    if not db:
                        return None
                    sql = (
                        f'SELECT column_name, data_type FROM "{db}".INFORMATION_SCHEMA.COLUMNS '
                        "WHERE LOWER(table_catalog) = LOWER(%s) AND LOWER(table_schema) = LOWER(%s) "
                        "AND LOWER(table_name) = LOWER(%s) ORDER BY ordinal_position"
                    )
                    cur.execute(sql, (db, sch, tbl))
                else:
                    db = (p.get("database") or "").strip()
                    sch = (p.get("schema") or "").strip()
                    tbl = raw_parts[0]
                    if not db:
                        return None
                    sql = (
                        f'SELECT column_name, data_type FROM "{db}".INFORMATION_SCHEMA.COLUMNS '
                        "WHERE LOWER(table_schema) = LOWER(%s) AND LOWER(table_name) = LOWER(%s) "
                        "ORDER BY ordinal_position"
                    )
                    cur.execute(sql, (sch, tbl))

                out = _rows_to_payload(list(cur.fetchall() or []))
                return out
    except Exception as e:
        logger.debug("Snowflake native column discovery failed for %s: %s", table_name, e)
        return None


def _bq_parse_table_id(table_name: str, default_project: str, default_dataset: str | None) -> tuple[str, str, str] | None:
    parts = [x.strip() for x in table_name.strip().split(".") if x.strip()]
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2 and default_project:
        return default_project, parts[0], parts[1]
    if len(parts) == 1 and default_project and default_dataset:
        return default_project, default_dataset, parts[0]
    return None


def list_bigquery_columns_native(creds: dict[str, Any], table_name: str) -> dict[str, Any] | None:
    """
    List columns via BigQuery client.get_table, then dataset INFORMATION_SCHEMA.COLUMNS.
    """
    try:
        from google.cloud import bigquery
        from google.oauth2 import service_account
    except ImportError:
        return None

    from app.services.integrations.bigquery import normalize_bigquery_payload

    p = normalize_bigquery_payload(dict(creds))
    project = (p.get("project_id") or "").strip()
    if not project:
        return None

    default_ds = (p.get("dataset") or "").strip() or None
    parsed = _bq_parse_table_id(table_name, project, default_ds)
    if not parsed:
        return None
    proj, ds, tbl = parsed
    for seg in (proj, ds, tbl):
        if not _SAFE_BQ_ID.match(seg):
            logger.debug("BigQuery native: skip unsafe id segment %r", seg)
            return None

    sa_json = p.get("service_account_json")
    try:
        if sa_json:
            if isinstance(sa_json, str):
                info = json.loads(sa_json)
            else:
                info = sa_json
            credentials = service_account.Credentials.from_service_account_info(info)
            client = bigquery.Client(project=project, credentials=credentials)
        else:
            client = bigquery.Client(project=project)
    except Exception as e:
        logger.debug("BigQuery client init failed: %s", e)
        return None

    full_ref = f"{proj}.{ds}.{tbl}"

    try:
        table_obj = client.get_table(full_ref)
        if table_obj.schema:
            partition_cols: list[str] = []
            if table_obj.time_partitioning:
                p_field = table_obj.time_partitioning.field
                if p_field:
                    partition_cols.append(p_field)
                else:
                    partition_cols.extend(["_PARTITIONTIME", "_PARTITIONDATE"])
            elif table_obj.range_partitioning:
                p_field = table_obj.range_partitioning.field
                if p_field:
                    partition_cols.append(p_field)
            cluster_cols = list(table_obj.clustering_fields or [])
            details: list[dict[str, Any]] = []
            for field in table_obj.schema:
                details.append(
                    {
                        "name": field.name,
                        "type": str(getattr(field, "field_type", "") or "unknown").lower(),
                        "is_partition": field.name in partition_cols,
                        "is_cluster": field.name in cluster_cols,
                    }
                )
            if "_PARTITIONTIME" in partition_cols and not any(c["name"] == "_PARTITIONTIME" for c in details):
                details.append(
                    {"name": "_PARTITIONTIME", "type": "timestamp", "is_partition": True, "is_cluster": False}
                )
            if "_PARTITIONDATE" in partition_cols and not any(c["name"] == "_PARTITIONDATE" for c in details):
                details.append({"name": "_PARTITIONDATE", "type": "date", "is_partition": True, "is_cluster": False})
            return {
                "columns": [c["name"] for c in details],
                "columns_details": details,
                "partition_cols": partition_cols,
                "cluster_cols": cluster_cols,
            }
    except Exception as e:
        logger.debug("BigQuery get_table failed for %s: %s", full_ref, e)

    try:
        sql = f"""
SELECT column_name, data_type
FROM `{proj}.{ds}.INFORMATION_SCHEMA.COLUMNS`
WHERE LOWER(table_catalog) = LOWER(@p)
  AND LOWER(table_schema) = LOWER(@d)
  AND LOWER(table_name) = LOWER(@t)
ORDER BY ordinal_position
"""
        job_config = bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("p", "STRING", proj),
                bigquery.ScalarQueryParameter("d", "STRING", ds),
                bigquery.ScalarQueryParameter("t", "STRING", tbl),
            ]
        )
        rows = list(client.query(sql, job_config=job_config).result())
        details: list[dict[str, Any]] = []
        for row in rows:
            cn = row["column_name"]
            dt = row["data_type"]
            if cn:
                details.append(
                    {
                        "name": str(cn),
                        "type": str(dt or "unknown").lower(),
                        "is_partition": False,
                        "is_cluster": False,
                    }
                )
        if details:
            return {
                "columns": [c["name"] for c in details],
                "columns_details": details,
                "partition_cols": [],
                "cluster_cols": [],
            }
    except Exception as e:
        logger.debug("BigQuery INFORMATION_SCHEMA columns failed for %s: %s", full_ref, e)

    return None


def column_discovery_error_hint(datasource: str, err_msg: str) -> str | None:
    """
    Map warehouse exceptions to a short, datasource-accurate user hint.
    Returns None when no specific guidance is inferred (caller uses a generic message).
    """
    lower = err_msg.lower()
    ds = (datasource or "").lower()

    # Infer platform from exception text when SQLAlchemy/driver wraps another warehouse.
    is_bigquery = (
        "bigquery" in lower
        or "google.cloud.bigquery" in lower
        or "bigquery.jobs.create" in lower
    )
    is_databricks = "databricks" in lower or "invalid access token" in lower
    is_snowflake = "snowflake" in lower

    if is_bigquery or ds == "bigquery":
        if "bigquery.jobs.create" in lower:
            return (
                "BigQuery denied running a metadata query: the integration identity needs "
                "bigquery.jobs.create (e.g. BigQuery Job User role) on the GCP project. "
                "Also grant read access to the dataset/table, then re-test under Integrations."
            )
        if "403" in err_msg or "access denied" in lower or "permission" in lower:
            return (
                "BigQuery access denied. In GCP IAM, grant the integration service account "
                "BigQuery Job User and BigQuery Data Viewer (or equivalent) on the project/dataset."
            )
        return (
            "BigQuery column discovery failed. Verify Integrations credentials and IAM roles "
            "(job creation + read access on the dataset)."
        )

    if is_databricks or ds == "databricks":
        if "invalid access token" in lower or "403" in err_msg:
            return (
                "Databricks rejected the access token (often an expired PAT). "
                "Update the token under Integrations for this connection."
            )
        return "Databricks column discovery failed. Check connection test status and credentials under Integrations."

    if is_snowflake or ds == "snowflake":
        if "authentication" in lower or "jwt" in lower or "390114" in err_msg:
            return (
                "Snowflake authentication failed. Verify username, password or key pair, "
                "and default role under Integrations."
            )
        if "403" in err_msg or "access denied" in lower or "insufficient privileges" in lower:
            return (
                "Snowflake denied metadata access. Grant USAGE on the database/schema and "
                "SELECT or INFORMATION_SCHEMA visibility on the table."
            )
        return "Snowflake column discovery failed. Check role grants and Integrations credentials."

    if "403" in err_msg or "access denied" in lower:
        return f"{datasource or 'Warehouse'} access denied. Check Integrations credentials and IAM/role grants."

    return None
