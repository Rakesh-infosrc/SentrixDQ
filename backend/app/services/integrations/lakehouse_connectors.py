"""
Lakehouse & Serving Stack Connectors (AWS Athena/Glue, ClickHouse Cloud, Aurora/RDS PostgreSQL).

Uses installed libraries cleanly:
- ClickHouse Cloud: works live via HTTPS SQL HTTP interface using `httpx` (already installed)
  or optional `clickhouse-connect`.
- AWS Athena / Glue: validates config + tests via `boto3`/`pyathena` when installed.
- PostgreSQL (Aurora / Prometheus RDS / Lakebase): validates config + tests via `psycopg2` when installed.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.services.integrations.base import TestResult, safe_failure, utc_now_iso


def normalize_athena_payload(payload: dict[str, Any]) -> dict[str, Any]:
    p = dict(payload or {})
    for k in ("aws_region", "s3_staging_dir", "catalog_name", "schema_name", "work_group", "aws_access_key_id", "aws_secret_access_key", "role_arn"):
        if k in p and p[k] is not None:
            v = str(p[k]).strip()
            if v:
                p[k] = v
            else:
                p.pop(k, None)
    p.setdefault("catalog_name", "AwsDataCatalog")
    p.setdefault("work_group", "primary")
    return p


def test_athena(payload: dict[str, Any]) -> TestResult:
    p = normalize_athena_payload(payload)
    region = p.get("aws_region")
    s3_staging = p.get("s3_staging_dir")
    if not region or not s3_staging:
        return safe_failure("aws_region and s3_staging_dir (s3://...) are required for AWS Athena.", p)
    if not str(s3_staging).startswith("s3://"):
        return safe_failure("s3_staging_dir must start with s3://", p)

    try:
        import boto3  # type: ignore
    except ImportError:
        return safe_failure(
            "Athena configuration validated, but `boto3` / `pyathena` is not installed in backend .venv. "
            "Install `pip install boto3 pyathena` to execute live Athena/Glue queries.",
            p,
        )

    start = time.perf_counter()
    try:
        client = boto3.client(
            "athena",
            region_name=region,
            aws_access_key_id=p.get("aws_access_key_id"),
            aws_secret_access_key=p.get("aws_secret_access_key"),
        )
        client.list_work_groups(MaxResults=5)
        ms = round((time.perf_counter() - start) * 1000, 2)
        return TestResult(status="success", message=f"AWS Athena reachable in {region} ({ms} ms).", last_tested_ts=utc_now_iso())
    except Exception as e:
        return safe_failure(f"AWS Athena connection failed: {e}", p)


def normalize_clickhouse_payload(payload: dict[str, Any]) -> dict[str, Any]:
    p = dict(payload or {})
    for k in ("host", "username", "password", "database", "protocol"):
        if k in p and p[k] is not None:
            v = str(p[k]).strip()
            if v:
                p[k] = v
            else:
                p.pop(k, None)
    if "port" in p and p["port"] is not None:
        try:
            p["port"] = int(p["port"])
        except Exception:
            p["port"] = 8443
    p.setdefault("port", 8443)
    p.setdefault("protocol", "https")
    p.setdefault("database", "default")
    return p


def clickhouse_http_query(creds: dict[str, Any], sql_query: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Execute SQL over ClickHouse HTTP/HTTPS interface returning (columns, rows) via httpx."""
    p = normalize_clickhouse_payload(creds)
    proto = p.get("protocol", "https")
    host = p["host"]
    port = int(p.get("port", 8443))
    url = f"{proto}://{host}:{port}/"
    auth = (p.get("username", "default"), p.get("password", "")) if p.get("username") else None
    params = {"database": p.get("database", "default"), "default_format": "JSON"}
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(url, params=params, content=sql_query.encode("utf-8"), auth=auth)
    resp.raise_for_status()
    data = resp.json()
    meta = data.get("meta") or []
    cols = [str(m.get("name")) for m in meta]
    rows = [tuple(r.get(c) for c in cols) for r in (data.get("data") or [])]
    return cols, rows


def test_clickhouse(payload: dict[str, Any]) -> TestResult:
    p = normalize_clickhouse_payload(payload)
    if not p.get("host"):
        return safe_failure("ClickHouse host is required.", p)
    start = time.perf_counter()
    try:
        _, rows = clickhouse_http_query(p, "SELECT 1 AS ok")
        ms = round((time.perf_counter() - start) * 1000, 2)
        if rows and rows[0][0] == 1:
            return TestResult(status="success", message=f"ClickHouse Cloud connected ({ms} ms).", last_tested_ts=utc_now_iso())
        return safe_failure("ClickHouse responded unexpectedly to SELECT 1.", p)
    except Exception as e:
        return safe_failure(f"ClickHouse connection failed: {e}", p)


def normalize_postgresql_payload(payload: dict[str, Any]) -> dict[str, Any]:
    p = dict(payload or {})
    for k in ("host", "database", "username", "password", "sslmode"):
        if k in p and p[k] is not None:
            v = str(p[k]).strip()
            if v:
                p[k] = v
            else:
                p.pop(k, None)
    if "port" in p and p["port"] is not None:
        try:
            p["port"] = int(p["port"])
        except Exception:
            p["port"] = 5432
    p.setdefault("port", 5432)
    p.setdefault("sslmode", "require")
    return p


def test_postgresql(payload: dict[str, Any]) -> TestResult:
    p = normalize_postgresql_payload(payload)
    if not p.get("host") or not p.get("database"):
        return safe_failure("PostgreSQL host and database are required.", p)
    try:
        import psycopg2  # type: ignore
    except ImportError:
        return safe_failure(
            "PostgreSQL config validated, but `psycopg2-binary` is not installed in backend .venv. "
            "Install `pip install psycopg2-binary` to run live queries against Aurora/RDS PostgreSQL.",
            p,
        )

    start = time.perf_counter()
    try:
        with psycopg2.connect(
            host=p["host"],
            port=p["port"],
            dbname=p["database"],
            user=p.get("username"),
            password=p.get("password"),
            sslmode=p.get("sslmode", "require"),
            connect_timeout=10,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        ms = round((time.perf_counter() - start) * 1000, 2)
        return TestResult(status="success", message=f"PostgreSQL connected ({ms} ms).", last_tested_ts=utc_now_iso())
    except Exception as e:
        return safe_failure(f"PostgreSQL connection failed: {e}", p)


def discover_clickhouse_tables(creds: dict[str, Any], schema: str | None = None) -> dict[str, Any]:
    where_db = f"database = '{schema.replace(chr(39), '')}'" if schema else "database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')"
    _, rows = clickhouse_http_query(
        creds,
        f"SELECT database, name FROM system.tables WHERE {where_db} ORDER BY database, name LIMIT 500",
    )
    tables = [{"table_name": f"{db}.{tbl}", "schema": db, "name": tbl} for db, tbl in rows]
    return {"tables": tables, "count": len(tables)}


def discover_athena_tables(creds: dict[str, Any], schema: str | None = None) -> dict[str, Any]:
    try:
        import boto3  # type: ignore
    except ImportError:
        return {"tables": [], "count": 0}
    p = normalize_athena_payload(creds)
    glue = boto3.client(
        "glue",
        region_name=p["aws_region"],
        aws_access_key_id=p.get("aws_access_key_id"),
        aws_secret_access_key=p.get("aws_secret_access_key"),
    )
    dbs = [schema] if schema else [d["Name"] for d in (glue.get_databases().get("DatabaseList") or [])]
    tables: list[dict[str, Any]] = []
    for db in dbs[:20]:
        for t in glue.get_tables(DatabaseName=db).get("TableList") or []:
            tables.append({"table_name": f"{db}.{t['Name']}", "schema": db, "name": t["Name"]})
    return {"tables": tables, "count": len(tables)}


def discover_postgresql_tables(creds: dict[str, Any], schema: str | None = None) -> dict[str, Any]:
    try:
        import psycopg2  # type: ignore
    except ImportError:
        return {"tables": [], "count": 0}
    p = normalize_postgresql_payload(creds)
    tables: list[dict[str, Any]] = []
    with psycopg2.connect(
        host=p["host"],
        port=p["port"],
        dbname=p["database"],
        user=p.get("username"),
        password=p.get("password"),
        sslmode=p.get("sslmode", "require"),
        connect_timeout=10,
    ) as conn:
        with conn.cursor() as cur:
            sch_filter = f"AND table_schema = '{schema.replace(chr(39), '')}'" if schema else "AND table_schema NOT IN ('pg_catalog', 'information_schema')"
            cur.execute(
                f"SELECT table_schema, table_name FROM information_schema.tables WHERE table_type IN ('BASE TABLE', 'VIEW') {sch_filter} ORDER BY 1, 2 LIMIT 500"
            )
            for sch, tbl in cur.fetchall():
                tables.append({"table_name": f"{sch}.{tbl}", "schema": sch, "name": tbl})
    return {"tables": tables, "count": len(tables)}
