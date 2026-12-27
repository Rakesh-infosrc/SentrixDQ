from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from typing import Any
from urllib.parse import urlparse

from app.services.integrations.base import TestResult, safe_failure, utc_now_iso

SQL_TEST_TIMEOUT_SEC = 20


def _normalize_hostname(host: str) -> str:
    # Accept https://... or raw hostname.
    h = host.strip()
    if "://" in h:
        parsed = urlparse(h)
        return parsed.netloc or parsed.path
    return h


def normalize_databricks_payload(payload: dict[str, Any]) -> dict[str, Any]:
    p = dict(payload)
    # Common aliases
    if "host" in p and "server_hostname" not in p:
        p["server_hostname"] = _normalize_hostname(str(p["host"]))
    if "token" in p and "access_token" not in p:
        p["access_token"] = p["token"]
    if "http_path" not in p and "cluster" in p:
        p["http_path"] = str(p["cluster"]).strip()
    # Coerce to strings so Thrift encoder never gets non-strings ("encoding without a string argument")
    # Only set if value is truthy (not None, not empty string)
    for key in ("server_hostname", "http_path", "access_token"):
        if key in p and p[key] is not None:
            val = str(p[key]).strip()
            if val:  # Only set if non-empty after strip
                p[key] = val
            else:
                # Remove empty values so validation can catch missing fields
                p.pop(key, None)
    return p


def _test_databricks_sql(p: dict[str, Any], *, timeout_sec: int = SQL_TEST_TIMEOUT_SEC) -> TestResult:
    """Optional SQL warehouse probe; bounded so hung warehouses cannot block the API."""
    try:
        from databricks import sql  # type: ignore
    except Exception as e:
        return safe_failure(f"Databricks SQL connector not available: {e!r}", p)

    def _run() -> TestResult:
        with sql.connect(
            server_hostname=p["server_hostname"],
            http_path=p["http_path"],
            access_token=p["access_token"],
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchall()
        return TestResult(
            status="success",
            message="SQL warehouse reachable.",
            last_tested_ts=utc_now_iso(),
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_run)
        try:
            return future.result(timeout=timeout_sec)
        except FuturesTimeout:
            return safe_failure(
                f"SQL warehouse connection timed out after {timeout_sec}s. "
                "Start or resume the warehouse, or verify http_path.",
                p,
            )
        except Exception as e:
            return safe_failure(f"Databricks SQL connection failed: {e}", p)


def test_databricks(payload: dict[str, Any]) -> TestResult:
    p = normalize_databricks_payload(payload)
    if not p.get("access_token"):
        return safe_failure("Missing access token for Databricks.", p)
    if not p.get("server_hostname"):
        return safe_failure("Missing workspace host for Databricks.", p)

    from app.services.databricks_api import test_workspace_via_api

    start = time.perf_counter()
    ok, api_message = test_workspace_via_api(p)
    api_latency_ms = round((time.perf_counter() - start) * 1000, 2)
    if not ok:
        if p.get("http_path") and ("401" in api_message or "403" in api_message):
            sql_result = _test_databricks_sql(p)
            if sql_result.status == "success":
                return sql_result
        return safe_failure(api_message, p)

    if p.get("http_path"):
        sql_result = _test_databricks_sql(p)
        if sql_result.status == "success":
            return TestResult(
                status="success",
                message=f"Databricks workspace and SQL warehouse connected ({api_latency_ms} ms).",
                last_tested_ts=utc_now_iso(),
            )
        return TestResult(
            status="success",
            message=(
                f"{api_message} ({api_latency_ms} ms). "
                f"SQL warehouse check: {sql_result.message} "
                "Scope and catalog discovery still work; start the warehouse before running SQL rules."
            ),
            last_tested_ts=utc_now_iso(),
        )

    return TestResult(
        status="success",
        message=f"{api_message} ({api_latency_ms} ms).",
        last_tested_ts=utc_now_iso(),
    )
