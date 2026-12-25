"""
Databricks REST API client for table discovery.

Uses Databricks Unity Catalog API and Workspace API to discover tables
without requiring SQL connections.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

API_TEST_TIMEOUT_SEC = 15


def test_workspace_via_api(creds: dict[str, Any]) -> tuple[bool, str]:
    """Fast workspace connectivity check via Unity Catalog API (no SQL warehouse)."""
    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    if not host or not token:
        return False, "Missing workspace host or access token."

    base_url = _normalize_hostname(str(host))
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = requests.get(
            f"{base_url}/api/2.1/unity-catalog/catalogs",
            headers=headers,
            timeout=API_TEST_TIMEOUT_SEC,
        )
        if resp.status_code == 200:
            count = len(resp.json().get("catalogs", []))
            return True, f"Connected to Databricks Unity Catalog ({count} catalog(s))."
        if resp.status_code in (401, 403):
            return False, f"Authentication failed ({resp.status_code}): invalid or expired token."
        return False, f"Databricks API returned HTTP {resp.status_code}: {resp.text[:200]}"
    except requests.Timeout:
        return False, "Databricks API request timed out. Check workspace URL and network."
    except Exception as e:
        return False, f"Databricks API connection failed: {e}"


# Cache for API responses (TTL: 5 minutes)
_cache: dict[str, tuple[list[dict[str, Any]], float]] = {}
_CACHE_TTL = 300  # 5 minutes


def _normalize_hostname(host: str) -> str:
    """Normalize Databricks hostname to base URL."""
    h = host.strip()
    if not h.startswith("http"):
        h = f"https://{h}"
    parsed = urlparse(h)
    return f"{parsed.scheme}://{parsed.netloc}"


def _get_cache_key(host: str, schema: str | None) -> str:
    """Generate cache key for table discovery."""
    return f"{host}:{schema or 'all'}"


def _get_cached_tables(cache_key: str) -> list[dict[str, Any]] | None:
    """Get cached tables if still valid."""
    import time
    if cache_key in _cache:
        tables, timestamp = _cache[cache_key]
        if time.time() - timestamp < _CACHE_TTL:
            return tables
        del _cache[cache_key]
    return None


def _set_cached_tables(cache_key: str, tables: list[dict[str, Any]]) -> None:
    """Cache tables with timestamp."""
    import time
    _cache[cache_key] = (tables, time.time())


def _paginated_list(
    url: str,
    headers: dict[str, str],
    params: dict[str, Any],
    list_key: str,
    *,
    timeout: int = 15,
) -> list[dict[str, Any]]:
    """Follow Unity Catalog ``next_page_token`` pagination."""
    items: list[dict[str, Any]] = []
    page_params = dict(params)
    while True:
        resp = requests.get(url, headers=headers, params=page_params, timeout=timeout)
        if resp.status_code != 200:
            logger.warning(
                "UC paginated list failed for %s: HTTP %s %s",
                url,
                resp.status_code,
                resp.text[:200],
            )
            break
        data = resp.json()
        batch = data.get(list_key) or []
        if isinstance(batch, list):
            items.extend(batch)
        token = data.get("next_page_token")
        if not token:
            break
        page_params = {**params, "page_token": token}
    return items


def _fetch_tables_for_schema(
    base_url: str,
    headers: dict[str, str],
    catalog_name: str,
    schema_name: str,
    timeout: int = 15,
) -> list[dict[str, Any]]:
    """Fetch tables for a specific schema (used in parallel execution)."""
    tables: list[dict[str, Any]] = []
    try:
        tables_url = f"{base_url}/api/2.1/unity-catalog/tables"
        tables_params = {
            "catalog_name": catalog_name,
            "schema_name": schema_name,
        }
        table_list = _paginated_list(
            tables_url,
            headers,
            tables_params,
            "tables",
            timeout=timeout,
        )

        for table_info in table_list:
            table_name = table_info.get("name", "")
            if not table_name:
                continue

            full_name = f"{catalog_name}.{schema_name}.{table_name}"
            tables.append({
                "table_name": full_name,
                "schema": schema_name,
                "name": table_name,
                "catalog": catalog_name,
            })
    except Exception as e:
        logger.warning(f"Failed to fetch tables for {catalog_name}.{schema_name}: {e}")

    return tables


def discover_tables_via_api(creds: dict[str, Any], schema: str | None = None, catalog: str | None = None) -> list[dict[str, Any]]:
    """
    Discover tables from Databricks using REST API (Unity Catalog).
    Uses concurrent requests and caching for performance.
    
    Args:
        creds: Databricks credentials dict with 'host' and 'token' (or 'access_token')
        schema: Optional schema/catalog filter (format: "catalog.schema" or just "schema")
        catalog: Optional catalog name to filter (unity catalog).
    
    Returns:
        List of table dicts with keys: table_name, schema, name, catalog (optional)
    """
    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    
    if not host or not token:
        logger.warning("Missing Databricks credentials (host or token)")
        return []
    
    base_url = _normalize_hostname(host)
    headers = {"Authorization": f"Bearer {token}"}
    
    # Check cache first
    cache_key = f"{base_url}:{schema or 'all'}:{catalog or 'all'}"
    cached = _get_cached_tables(cache_key)
    if cached is not None:
        logger.debug(f"Returning cached tables for {cache_key}")
        return cached
    
    tables: list[dict[str, Any]] = []
    
    try:
        # Try Unity Catalog API first (preferred for modern Databricks)
        # List catalogs with shorter timeout
        catalogs_url = f"{base_url}/api/2.1/unity-catalog/catalogs"
        catalogs_resp = requests.get(catalogs_url, headers=headers, timeout=15)
        
        if catalogs_resp.status_code == 200:
            logger.info(f"Successfully connected to Databricks Unity Catalog API at {base_url}")
            catalogs_data = catalogs_resp.json()
            catalogs = catalogs_data.get("catalogs", [])
            logger.info(f"Found {len(catalogs)} catalog(s) in Databricks")
            
            # Filter by catalog if schema contains a dot (catalog.schema)
            catalog_filter = catalog
            schema_filter = schema
            if schema and "." in schema:
                parts = schema.split(".", 1)
                catalog_filter = catalog_filter or parts[0]
                schema_filter = parts[1] if len(parts) > 1 else None
            
            # Limit global catalog fan-out; targeted catalog discovery scans fully.
            if not catalog_filter:
                catalogs = catalogs[:20]

            # Collect schema requests first
            schema_requests: list[tuple[str, str]] = []

            for catalog_info in catalogs:
                catalog_name = catalog_info.get("name", "")
                if catalog_filter and catalog_name != catalog_filter:
                    continue

                # List schemas in this catalog (paginated)
                schemas_url = f"{base_url}/api/2.1/unity-catalog/schemas"
                schemas_params = {"catalog_name": catalog_name}
                try:
                    schemas = _paginated_list(
                        schemas_url,
                        headers,
                        schemas_params,
                        "schemas",
                        timeout=15,
                    )
                    logger.debug(f"Found {len(schemas)} schema(s) in catalog {catalog_name}")

                    # Only cap schema fan-out for unscoped global discovery
                    if not catalog_filter and not schema_filter:
                        schemas = schemas[:50]

                    for schema_info in schemas:
                        schema_name = schema_info.get("name", "")
                        if schema_filter and schema_name != schema_filter:
                            continue
                        schema_requests.append((catalog_name, schema_name))
                except Exception as e:
                    logger.warning(f"Failed to fetch schemas for catalog {catalog_name}: {e}")
                    continue
            
            # Fetch tables concurrently (max 10 parallel requests)
            if schema_requests:
                executor = None
                try:
                    executor = ThreadPoolExecutor(max_workers=10)
                    futures = {
                        executor.submit(_fetch_tables_for_schema, base_url, headers, cat, sch): (cat, sch)
                        for cat, sch in schema_requests
                    }
                    
                    for future in as_completed(futures):
                        try:
                            schema_tables = future.result(timeout=15)
                            tables.extend(schema_tables)
                        except (KeyboardInterrupt, SystemExit) as e:
                            # Shutdown signal - cancel remaining futures and exit immediately
                            for f in futures:
                                try:
                                    f.cancel()
                                except Exception:
                                    pass
                            try:
                                import sys
                                if sys.version_info >= (3, 9):
                                    executor.shutdown(wait=False, cancel_futures=True)
                                else:
                                    executor.shutdown(wait=False)
                            except Exception:
                                pass
                            raise e
                        except Exception as e:
                            # Check if this is a cancellation during shutdown
                            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                                raise
                            catalog_name, schema_name = futures[future]
                            logger.warning(f"Failed to fetch tables for {catalog_name}.{schema_name}: {e}")
                finally:
                    if executor:
                        # Shutdown executor gracefully, but don't wait too long
                        try:
                            # cancel_futures is available in Python 3.9+
                            import sys
                            if sys.version_info >= (3, 9):
                                executor.shutdown(wait=False, cancel_futures=True)
                            else:
                                executor.shutdown(wait=False)
                        except (KeyboardInterrupt, SystemExit):
                            # During shutdown, just exit
                            raise
                        except Exception:
                            pass  # Ignore errors during shutdown
        else:
            # Unity Catalog API not available or returned error
            logger.warning(f"Unity Catalog API returned status {catalogs_resp.status_code}: {catalogs_resp.text[:200]}")
            # Fallback to SQL-based discovery
            hive_tables = _discover_hive_metastore_via_sql(creds, schema)
            logger.info(f"Fallback to SQL discovered {len(hive_tables)} table(s)")
            if hive_tables:
                tables.extend(hive_tables)
        
        # If no Unity Catalog tables found and SQL fallback didn't work, try Hive Metastore again
        if not tables:
            logger.info("No tables found via Unity Catalog, trying Hive Metastore via SQL as final fallback")
            hive_tables = _discover_hive_metastore_via_sql(creds, schema)
            tables.extend(hive_tables)
            logger.info(f"Found {len(hive_tables)} table(s) from Hive Metastore fallback")
        
        logger.info(f"Total tables discovered: {len(tables)}")
        # Cache the results
        _set_cached_tables(cache_key, tables)
        
        return tables
        
    except requests.exceptions.RequestException as e:
        logger.warning(f"Databricks REST API request failed: {e}")
        # Fallback to SQL-based discovery
        hive_tables = _discover_hive_metastore_via_sql(creds, schema)
        logger.info(f"Fallback to SQL discovered {len(hive_tables)} table(s)")
        return hive_tables
    except Exception as e:
        logger.error(f"Unexpected error discovering Databricks tables: {e}", exc_info=True)
        return []


def _discover_hive_metastore_via_sql(creds: dict[str, Any], schema: str | None) -> list[dict[str, Any]]:
    """
    Fallback: Discover tables from Hive Metastore using SQL connector.
    
    This is used when Unity Catalog API is not available or returns no results.
    """
    from app.services.integrations.databricks import normalize_databricks_payload
    
    try:
        from databricks import sql  # type: ignore
    except ImportError:
        logger.warning("Databricks SQL connector not available for fallback")
        return []
    
    p = normalize_databricks_payload(creds)
    required = ["server_hostname", "http_path", "access_token"]
    if not all(p.get(k) for k in required):
        return []
    
    tables: list[dict[str, Any]] = []
    
    try:
        with sql.connect(
            server_hostname=p["server_hostname"],
            http_path=p["http_path"],
            access_token=p["access_token"],
        ) as conn:
            with conn.cursor() as cur:
                if schema:
                    cur.execute(
                        """
                        SELECT table_schema, table_name 
                        FROM information_schema.tables 
                        WHERE table_schema = ?
                        ORDER BY table_schema, table_name
                        """,
                        (schema,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT table_schema, table_name 
                        FROM information_schema.tables 
                        WHERE table_type = 'BASE TABLE'
                        ORDER BY table_schema, table_name
                        """
                    )
                
                rows = cur.fetchall()
                for row in rows:
                    table_schema = str(row[0]) if row[0] else "default"
                    table_name = str(row[1]) if row[1] else ""
                    if table_name:
                        full_name = f"{table_schema}.{table_name}" if table_schema != "default" else table_name
                        tables.append({
                            "table_name": full_name,
                            "schema": table_schema,
                            "name": table_name,
                            "database": "default",  # Hive Metastore default database
                        })
    except Exception as e:
        logger.warning(f"Hive Metastore SQL discovery failed: {e}")
    
    return tables


def get_unity_catalog_table_schema_rest(
    creds: dict[str, Any],
    full_table_name: str,
) -> dict[str, Any] | None:
    """
    Load column list from Unity Catalog Tables API (GET /api/2.1/unity-catalog/tables/{name}).
    Works when SQL warehouse session catalog/schema does not match the table FQN.

    Expects full_table_name as catalog.schema.table (three parts). Returns None if not UC / not found.
    """
    from urllib.parse import quote

    parts = [p.strip() for p in full_table_name.strip().strip(".").split(".") if p.strip()]
    
    # Smart Fallback for 1-part and 2-part names using connection defaults
    if len(parts) < 3:
        catalog = creds.get("catalog") or creds.get("database") or "main" # Unity Catalog default is usually 'main'
        schema = creds.get("schema") or "default"
        if len(parts) == 1:
            parts = [catalog, schema, parts[0]]
        elif len(parts) == 2:
            parts = [catalog, parts[0], parts[1]]
            
    if len(parts) != 3:
        return None

    host = creds.get("host") or creds.get("server_hostname")
    token = creds.get("token") or creds.get("access_token")
    if not host or not token:
        return None

    base_url = _normalize_hostname(host)
    headers = {"Authorization": f"Bearer {token}"}
    name = f"{parts[0]}.{parts[1]}.{parts[2]}"
    urls = [
        f"{base_url}/api/2.1/unity-catalog/tables/{name}",
        f"{base_url}/api/2.1/unity-catalog/tables/{quote(name, safe='')}",
    ]

    for url in urls:
        try:
            resp = requests.get(url, headers=headers, timeout=30)
            if resp.status_code != 200:
                logger.debug("UC tables GET %s -> %s %s", url, resp.status_code, resp.text[:200])
                continue
            body = resp.json()
            raw_cols = body.get("columns")
            if not isinstance(raw_cols, list) or not raw_cols:
                continue
            columns_details: list[dict[str, Any]] = []
            for c in raw_cols:
                if not isinstance(c, dict):
                    continue
                col_name = c.get("name")
                if not col_name:
                    continue
                type_txt = (
                    c.get("type_text")
                    or c.get("type_name")
                    or c.get("data_type")
                    or "unknown"
                )
                part_idx = c.get("partition_index")
                columns_details.append(
                    {
                        "name": str(col_name),
                        "type": str(type_txt).lower(),
                        "is_partition": part_idx is not None,
                        "is_cluster": False,
                    }
                )
            if not columns_details:
                continue
            return {
                "columns": [c["name"] for c in columns_details],
                "columns_details": columns_details,
            }
        except requests.RequestException as e:
            logger.debug("UC tables GET failed for %s: %s", url, e)
            continue
    return None
