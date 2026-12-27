import logging
import re
import requests
from typing import Any, Dict, List, Set, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from databricks import sql # type: ignore
from app.services.platform.store_factory import get_secret_store
from app.services.results_store import get_latest_table_stats
from app.services.lineage.request_lineage_cache import (
    _MISSING,
    get_request_lineage_cache,
    materialize_lineage_snapshot_from_ids,
)

logger = logging.getLogger(__name__)

class LineageService:
    """
    Expert-level service for Medallion Data Lineage.
    Leverages Unity Catalog (system.access.table_lineage) to build interactive graphs.
    """

    _blast_radius_cache: Dict[str, int] = {} # [NEW] Performance cache (Shared across instances)

    def __init__(self, datasource: str, connection_id: str):
        from app.services.lineage.lineage_datasource_policy import assert_lineage_service_allowed

        assert_lineage_service_allowed(datasource)
        self.datasource = datasource
        self.connection_id = connection_id
        self._cache: Dict[str, Dict[str, Any]] = {}

    def _get_credentials(self) -> Dict[str, str]:
        creds = get_secret_store().load_secret(self.datasource, self.connection_id)
        if not creds and (self.datasource or "").strip().lower() == "databricks":
            try:
                from app.services.databricks.workspace_identity import (
                    WORKSPACE_CONNECTION_ID,
                    is_workspace_identity_active,
                    resolve_sql_credentials,
                )

                if self.connection_id == WORKSPACE_CONNECTION_ID or is_workspace_identity_active():
                    creds = resolve_sql_credentials(prefer_user=True)
            except Exception as exc:
                logger.debug("Workspace identity SQL fallback failed for lineage: %s", exc)
        if not creds:
            raise Exception("Lineage Discovery Error: Missing credentials")

        from app.services.integrations.databricks import normalize_databricks_payload

        normalized = normalize_databricks_payload(dict(creds))
        host = normalized.get("server_hostname") or ""
        token = normalized.get("access_token") or ""
        http_path = normalized.get("http_path") or ""

        if not http_path:
            raise ValueError(
                "Databricks lineage requires an SQL warehouse HTTP path. "
                "Add http_path on the BI connection, or link a Databricks warehouse connection "
                "with the same workspace URL (Integrations → Data Warehouses)."
            )
        if not host or not token:
            raise ValueError(
                "Databricks lineage requires workspace host and access token on the connection."
            )
        return {
            "host": host,
            "token": token,
            "http_path": http_path,
        }

    def _lineage_cache(self):
        return get_request_lineage_cache()

    def _cached_upstream(self, table_name: str) -> list[Dict[str, Any]] | None:
        cache = self._lineage_cache()
        if not cache:
            return None
        key = cache.upstream_key(self.connection_id, table_name)
        hit = cache.get(key)
        if hit is not _MISSING:
            return hit
        return None

    def _store_upstream(self, table_name: str, value: List[Dict[str, Any]]) -> None:
        cache = self._lineage_cache()
        if cache:
            cache.set(cache.upstream_key(self.connection_id, table_name), value)

    def _cached_downstream(self, table_name: str) -> list[Dict[str, Any]] | None:
        cache = self._lineage_cache()
        if not cache:
            return None
        key = cache.downstream_key(self.connection_id, table_name)
        hit = cache.get(key)
        if hit is not _MISSING:
            return hit
        return None

    def _store_downstream(self, table_name: str, value: List[Dict[str, Any]]) -> None:
        cache = self._lineage_cache()
        if cache:
            cache.set(cache.downstream_key(self.connection_id, table_name), value)

    def _fetch_describe_detail_row(self, cursor: Any, table_name: str) -> Any:
        cache = self._lineage_cache()
        if cache:
            key = cache.describe_detail_key(self.connection_id, table_name)
            hit = cache.get(key)
            if hit is not _MISSING:
                return hit
        cursor.execute(f"DESCRIBE DETAIL {table_name}")
        row = cursor.fetchone()
        if cache:
            cache.set(cache.describe_detail_key(self.connection_id, table_name), row)
        return row

    def snapshot_cached_table_lineage(
        self,
        table_name: str,
        *,
        lineage_dag: Dict[str, Any] | None = None,
        pipeline: Dict[str, Any] | None = None,
        reason: str = "request_cache",
    ) -> None:
        """Persist upstream/downstream IDs already in the request cache."""
        cache = self._lineage_cache()
        if not cache:
            return
        up_hit = cache.get(cache.upstream_key(self.connection_id, table_name))
        down_hit = cache.get(cache.downstream_key(self.connection_id, table_name))
        if up_hit is _MISSING and down_hit is _MISSING:
            return
        upstream_ids = [u["id"] for u in (up_hit if up_hit is not _MISSING else []) if u.get("type") == "table"]
        downstream_ids = [d["id"] for d in (down_hit if down_hit is not _MISSING else []) if d.get("type") == "table"]
        if not upstream_ids and not downstream_ids:
            return
        materialize_lineage_snapshot_from_ids(
            datasource=self.datasource,
            connection_id=self.connection_id,
            table_name=table_name,
            upstream_ids=upstream_ids,
            downstream_ids=downstream_ids,
            reason=reason,
            lineage_dag=lineage_dag,
            pipeline=pipeline,
        )

    def get_upstream_table_ids(self, cursor: Any, table_name: str) -> List[str]:
        return [u["id"] for u in self._get_upstream_for_table(cursor, table_name) if u.get("type") == "table"]

    def get_downstream_table_ids(self, cursor: Any, table_name: str) -> List[str]:
        return [d["id"] for d in self._get_downstream_for_table(cursor, table_name) if d.get("type") == "table"]

    def _get_upstream_for_table(self, cursor: Any, table_name: str) -> List[Dict[str, Any]]:
        """Queries Unity Catalog for both table-level parents and physical path-level origins."""
        cached = self._cached_upstream(table_name)
        if cached is not None:
            return cached

        def run_query(cur):
            query = f"""
            SELECT DISTINCT 
                source_table_full_name,
                source_path,
                source_type
            FROM system.access.table_lineage 
            WHERE LOWER(target_table_full_name) = LOWER('{table_name}')
            """
            cur.execute(query)
            results = []
            for row in cur.fetchall():
                if row[0]: # source_table_full_name
                    results.append({"id": row[0], "type": "table"})
                elif row[1]: # source_path
                    results.append({"id": row[1], "type": "path", "source_type": row[2]})
            return results

        try:
            if cursor:
                result = run_query(cursor)
                self._store_upstream(table_name, result)
                return result
            
            # Fallback: Create own connection
            creds = self._get_credentials()
            host = creds['host'].replace('https://', '').strip('/')
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    result = run_query(cur)
                    self._store_upstream(table_name, result)
                    return result
        except Exception as e:
            logger.warning(f"Lineage lookup failed for {table_name}: {e}")
            return []

    def _get_downstream_for_table(self, cursor: Any, table_name: str) -> List[Dict[str, Any]]:
        """Queries Unity Catalog for downstream dependent assets (Blast Radius)."""
        cached = self._cached_downstream(table_name)
        if cached is not None:
            return cached

        def run_query(cur):
            query = f"""
            SELECT DISTINCT 
                target_table_full_name,
                target_path,
                target_type
            FROM system.access.table_lineage 
            WHERE LOWER(source_table_full_name) = LOWER('{table_name}')
            """
            cur.execute(query)
            results = []
            for row in cur.fetchall():
                if row[0]: # target_table_full_name
                    results.append({"id": row[0], "type": "table"})
                elif row[1]: # target_path
                    results.append({"id": row[1], "type": "path", "target_type": row[2]})
            return results

        try:
            if cursor:
                result = run_query(cursor)
                self._store_downstream(table_name, result)
                return result
            
            # Fallback: Create own connection
            creds = self._get_credentials()
            host = creds['host'].replace('https://', '').strip('/')
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    result = run_query(cur)
                    self._store_downstream(table_name, result)
                    return result
        except Exception as e:
            logger.warning(f"Downstream lineage lookup failed for {table_name}: {e}")
            return []

    def _get_column_upstreams(self, cursor: Any, target_table: str, target_cols: List[str]) -> Dict[str, List[str]]:
        """
        Maps target columns to their direct source columns per table.
        Returns { source_table: [source_cols] }
        """
        if not target_cols:
            return {}
            
        try:
            # Prepare SQL-safe column list
            cols_csv = ",".join([f"'{c}'" for c in target_cols])
            query = f"""
            SELECT DISTINCT source_table_full_name, source_column_name
            FROM system.access.column_lineage
            WHERE target_table_full_name = '{target_table}'
            AND target_column_name IN ({cols_csv})
            AND source_table_full_name IS NOT NULL
            """
            cursor.execute(query)
            mapping = {}
            for row in cursor.fetchall():
                src_table, src_col = row[0], row[1]
                if src_table not in mapping:
                    mapping[src_table] = []
                mapping[src_table].append(src_col)
            return mapping
        except Exception as e:
            logger.warning(f"Column lineage lookup failed for {target_table}: {e}")
            return {}

    def get_column_lineage(self, target_table: str, target_cols: List[str]) -> Dict[str, Any]:
        """Public API to fetch column-level lineage for a specific list of columns."""
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        # Pre-populate with target columns to ensure they show up in UI even without upstream links
        col_records = {c: {"name": c, "sources": []} for c in target_cols if c}
        
        with sql.connect(
                        server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
            http_path=creds["http_path"],
            access_token=creds["token"]
        ) as conn:
            with conn.cursor() as cur:
                cols_csv = ",".join([f"'{c}'" for c in target_cols if c])
                query = f"""
                SELECT DISTINCT target_column_name, source_table_full_name, source_column_name
                FROM system.access.column_lineage
                WHERE target_table_full_name = '{target_table}'
                AND target_column_name IN ({cols_csv})
                AND source_table_full_name IS NOT NULL
                """
                cur.execute(query)
                
                for row in cur.fetchall():
                    target_col, src_table, src_col = row[0], row[1], row[2]
                    if target_col in col_records:
                        col_records[target_col]["sources"].append({
                            "table": src_table,
                            "column": src_col
                        })
                
                return {
                    "table_name": target_table,
                    "columns": list(col_records.values())
                }

    def get_downstream_impact_count(self, table_name: str) -> int:
        """Calculates the direct downstream impact count (Blast Radius) with caching."""
        if table_name in self._blast_radius_cache:
            return self._blast_radius_cache[table_name]
            
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    downstreams = self._get_downstream_for_table(cur, table_name)
                    count = len(downstreams)
                    self._blast_radius_cache[table_name] = count
                    return count
        except Exception as e:
            logger.warning(f"Failed to fetch blast radius for {table_name}: {e}")
            return 0

    def _infer_layer(self, table_name: str) -> str:
        """Infers the Medallion layer (Gold/Silver/Bronze) from the FQN."""
        name = table_name.lower()
        if ".gold." in name or "gold_" in name:
            return "gold"
        if ".silver." in name or "silver_" in name:
            return "silver"
        if ".bronze." in name or "bronze_" in name:
            return "bronze"
        return "source"

    def classify_source(self, location: str) -> Dict[str, str]:
        """Classifies the physical data source based on its storage location path."""
        if not location:
            return {"type": "unknown", "label": "Unknown Source"}
            
        location_lower = location.lower()
        if "volumes" in location_lower:
            return {
                "type": "volume_csv",
                "label": "CSV (Volume)"
            }
        elif location.startswith("s3://"):
            return {
                "type": "s3",
                "label": "S3"
            }
        elif location.startswith("abfss://"):
            return {
                "type": "adls",
                "label": "ADLS"
            }
        elif "dbfs:/user/hive/warehouse" in location_lower:
            return {
                "type": "managed",
                "label": "Managed Table"
            }
        else:
            return {
                "type": "unknown",
                "label": "Unknown Source"
            }

    def _get_table_location(self, cursor: Any, table_name: str) -> Optional[str]:
        """Runs DESCRIBE DETAIL to fetch the physical location of a table."""
        try:
            row = self._fetch_describe_detail_row(cursor, table_name)
            if row:
                return row[4] # Location index
            return None
        except Exception as e:
            logger.warning(f"Could not fetch location for {table_name}: {e}")
            return None

    def build_lineage_graph(
        self,
        target_table_name: str,
        target_columns: List[str] = None,
        max_depth: int = 3,
        enrich_dq_stats: bool = True,
    ) -> Dict[str, Any]:
        """
        Builds a full recursive DAG for a table in React Flow format including physical sources.
        Now propagates column-level lineage if target_columns are provided.
        """
        # 0. Ensure we are using the full FQN if possible
        full_table_name = target_table_name
        
        cache_key = f"{full_table_name}_{hash(tuple(target_columns or []))}_{max_depth}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        
        with sql.connect(
                        server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
            http_path=creds["http_path"],
            access_token=creds["token"]
        ) as conn:
            with conn.cursor() as cur:
                # 0.5. If the table name doesn't have 2 dots, try to find the full FQN in UC
                if target_table_name.count(".") < 2:
                    try:
                        cur.execute(f"SELECT table_catalog, table_schema, table_name FROM system.information_schema.tables WHERE table_name = '{target_table_name.split('.')[-1]}' LIMIT 1")
                        row = cur.fetchone()
                        if row:
                            full_table_name = f"{row[0]}.{row[1]}.{row[2]}"
                            logger.info(f"[Lineage] Resolved short name '{target_table_name}' to FQN '{full_table_name}'")
                    except Exception as e:
                        logger.warning(f"[Lineage] FQN Resolution failed for {target_table_name}: {e}")

                nodes = []
                edges = []
                visited = set()
                table_parents_map = {} 
                table_to_relevant_cols = {full_table_name: target_columns or []}
                source_nodes_registry = {} 
                level_map: Dict[int, List[str]] = {}
                
                def traverse(table: str, depth: int):
                    if depth > max_depth or table in visited:
                        return
                    
                    visited.add(table)
                    
                    if depth not in level_map:
                        level_map[depth] = []
                    level_map[depth].append(table)

                    # 1. Table Lineage
                    upstreams = self._get_upstream_for_table(cur, table)
                    table_parents = [u["id"] for u in upstreams if u["type"] == "table"]
                    table_parents_map[table] = table_parents

                    # 2. Column Lineage (Propagate backwards)
                    relevant_cols = table_to_relevant_cols.get(table, [])
                    column_trace = self._get_column_upstreams(cur, table, relevant_cols)
                    
                    for u in upstreams:
                        uid = u["id"]
                        if u["type"] == "table":
                            # Attribute columns to this parent
                            if uid not in table_to_relevant_cols:
                                table_to_relevant_cols[uid] = []
                            # Add specifically traced columns
                            table_to_relevant_cols[uid].extend(column_trace.get(uid, []))
                            # De-duplicate
                            table_to_relevant_cols[uid] = list(set(table_to_relevant_cols[uid]))

                            edge_id = f"{uid}->{table}"
                            edges.append({
                                "id": edge_id,
                                "source": uid,
                                "target": table,
                                "animated": True
                            })
                            traverse(uid, depth + 1)
                        elif u["type"] == "path":
                            # (Omitted Path processing for brevity, same as before)
                            if uid not in source_nodes_registry:
                                classification = self.classify_source(uid)
                                source_nodes_registry[uid] = {
                                    "id": f"src_{uid}",
                                    "type": "source",
                                    "data": {
                                        "label": uid.split("/")[-1] or classification["label"],
                                        "source_type": classification["type"],
                                        "source_label": classification["label"],
                                        "path": uid
                                    },
                                    "position": { "x": 0, "y": 0 }
                                }
                            
                            src_node = source_nodes_registry[uid]
                            edges.append({"id": f"{src_node['id']}->{table}", "source": src_node["id"], "target": table, "animated": True, "style": { "stroke": "#94a3b8", "strokeDasharray": "5 5" }})

                # build the graph...
                try:
                    traverse(full_table_name, 0)
                except Exception as e:
                    logger.error(f"Error building lineage: {e}")

                if not visited:
                    visited.add(target_table_name)
                    level_map[0] = [target_table_name]
                    table_parents_map[target_table_name] = []

                # Finalize... Same as before but add columns to data
                max_table_level = max(level_map.keys()) if level_map else 0
                source_level = max_table_level + 1
                
                leaf_nodes = [t for t, parents in table_parents_map.items() if not parents]
                for leaf in leaf_nodes:
                    has_path_source = any(e["target"] == leaf and e["source"].startswith("src_") for e in edges)
                    if not has_path_source:
                        location = self._get_table_location(cur, leaf)
                        if location and location not in source_nodes_registry:
                            classification = self.classify_source(location)
                            source_id = f"src_fallback_{leaf}"
                            source_nodes_registry[location] = { "id": source_id, "type": "source", "data": { "label": location.split("/")[-1] or classification["label"], "source_type": classification["type"], "source_label": classification["label"], "path": location }, "position": { "x": 0, "y": 0 } }
                            edges.append({ "id": f"{source_id}->{leaf}", "source": source_id, "target": leaf, "animated": True, "style": { "stroke": "#94a3b8", "strokeDasharray": "5 5" }})

                for idx, src_node in enumerate(source_nodes_registry.values()):
                    src_node["position"] = { "x": idx * 300, "y": source_level * 150 }
                    nodes.append(src_node)

                for lvl, tables_at_lvl in level_map.items():
                    for i, t in enumerate(tables_at_lvl):
                        if enrich_dq_stats:
                            try:
                                stats = get_latest_table_stats(self.datasource, t)
                            except Exception as stats_err:
                                logger.debug("Lineage stats enrichment skipped for %s: %s", t, stats_err)
                                stats = {"failed": 0, "last_run": None, "total_count": 0}
                        else:
                            stats = {"failed": 0, "last_run": None, "total_count": 0}
                        nodes.append({
                            "id": t,
                            "type": "medallion",
                            "data": { 
                                "label": t.split(".")[-1], 
                                "full_name": t,
                                "layer": self._infer_layer(t),
                                "columns": table_to_relevant_cols.get(t, []), 
                                "failed_rules_count": stats.get("failed", 0),
                                "last_run": stats.get("last_run")
                            },
                            "position": { "x": i * 250, "y": lvl * 150 },
                        })
                
                result = {
                    "target": target_table_name,
                    "nodes": nodes,
                    "edges": edges,
                    "levels": {str(k): v for k, v in level_map.items()}
                }
                
                self._cache[cache_key] = result
                self.snapshot_cached_table_lineage(full_table_name, lineage_dag=result, reason="build_lineage_graph")
                return result

    def get_column_lineage(self, table_name: str, target_columns: List[str]) -> Dict[str, Any]:
        """
        Fetches upstream column-level lineage for a specific set of target columns.
        """
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        column_map: Dict[str, List[Dict[str, str]]] = {col: [] for col in target_columns}
        
        try:
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    query = f"""
                    SELECT 
                        target_column_name,
                        source_table_full_name,
                        source_column_name
                    FROM system.access.column_lineage
                    WHERE target_table_full_name = '{table_name}'
                    """
                    cur.execute(query)
                    rows = cur.fetchall()
                    
                    for row in rows:
                        t_col, s_table, s_col = row[0], row[1], row[2]
                        if t_col in column_map:
                            column_map[t_col].append({
                                "table": s_table,
                                "column": s_col
                            })
        except Exception as e:
            logger.warning(f"Column lineage discovery failed: {e}")

        # Format as requested (7e91bf)
        formatted_columns = []
        for col, sources in column_map.items():
            formatted_columns.append({
                "column": col,
                "sources": sources
            })

        return {
            "table": table_name,
            "columns": formatted_columns
        }

    def get_table_metadata(self, table_name: str) -> Dict[str, Any]:
        """Fetches extended metadata for a table (size, row count, owner, last modified)."""
        cache = self._lineage_cache()
        if cache:
            meta_key = cache.table_metadata_key(self.connection_id, table_name)
            hit = cache.get(meta_key)
            if hit is not _MISSING:
                return hit

        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    # 1. Basic detail (location, size, format, last modified) — cached per request
                    detail = self._fetch_describe_detail_row(cur, table_name)
                    
                    # 2. Extended properties (owner, statistics if available)
                    cur.execute(f"DESCRIBE TABLE EXTENDED {table_name}")
                    extended = cur.fetchall()
                    
                    ext_map = {}
                    for row in extended:
                        if row[0] and not row[0].startswith('#'):
                            key = str(row[0]).strip().lower()
                            val = str(row[1]) if row[1] else ""
                            ext_map[key] = val
                    
                    # 3. Extract statistics (it usually looks like "1048576 bytes, 15000 rows")
                    raw_stats = ext_map.get("statistics", "")
                    inferred_rows = 0
                    if "rows" in raw_stats:
                        try:
                            # Simple regex or split to get row count if available
                            inferred_rows = int(re.search(r'(\d+)\s+rows', raw_stats).group(1))
                        except Exception:
                            pass

                    res = {
                        "name": table_name,
                        "format": str(detail[0]) if (detail and len(detail) > 0) else "delta",
                        "location": str(detail[4]) if (detail and len(detail) > 4) else None,
                        "created_at": str(detail[5]) if (detail and len(detail) > 5) else None,
                        "last_modified": str(detail[6]) if (detail and len(detail) > 6) else None,
                        "size_bytes": int(detail[9]) if (detail and len(detail) > 9 and detail[9]) else (int(detail[8]) if (detail and len(detail) > 8 and detail[8]) else 0),
                        "row_count": inferred_rows,
                        "owner": ext_map.get("owner", "unknown"),
                        "provider": ext_map.get("provider", "unknown"),
                        "type": ext_map.get("type", "MANAGED")
                    }
                    if cache:
                        cache.set(cache.table_metadata_key(self.connection_id, table_name), res)
                    return res
        except Exception as e:
            logger.warning(f"Metadata lookup failed for {table_name}: {e}")
            return {"name": table_name, "error": str(e)}

    @lru_cache(maxsize=128)
    def _fetch_job_details(self, job_id: str) -> Dict[str, Any]:
        """Fetches Job Name and Schedule from Databricks API."""
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            import requests
            url = f"https://{host}/api/2.1/jobs/get?job_id={job_id}"
            headers = {"Authorization": f"Bearer {creds['token']}"}
            resp = requests.get(url, headers=headers, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                settings = data.get("settings", {})
                schedule = settings.get("schedule", {})
                return {
                    "name": settings.get("name", f"Job {job_id}"),
                    "schedule": schedule.get("quartz_cron_expression", "On-Demand"),
                    "timezone": schedule.get("timezone_id", "UTC")
                }
        except Exception as e:
            logger.warning(f"Failed to fetch job details for {job_id}: {e}")
        return {"name": f"Job {job_id}", "schedule": "Unknown", "timezone": "UTC"}

    @lru_cache(maxsize=128)
    def _fetch_dlt_details(self, pipeline_id: str) -> Dict[str, Any]:
        """Fetches DLT Pipeline Name and Schedule from Databricks API."""
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            import requests
            url = f"https://{host}/api/2.0/pipelines/{pipeline_id}"
            headers = {"Authorization": f"Bearer {creds['token']}"}
            resp = requests.get(url, headers=headers, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                spec = data.get("spec", {})
                # DLT schedules can be continuous or triggered
                mode = spec.get("continuous", False)
                return {
                    "name": spec.get("name", f"DLT {pipeline_id}"),
                    "schedule": "Continuous" if mode else "Triggered/Scheduled",
                    "timezone": "UTC"
                }
        except Exception as e:
            logger.warning(f"Failed to fetch DLT details for {pipeline_id}: {e}")
        return {"name": f"DLT {pipeline_id}", "schedule": "Unknown", "timezone": "UTC"}

    def get_upstream_pipeline(self, table_name: str) -> Optional[Dict[str, Any]]:
        """
        Queries Unity Catalog's table_lineage for the process (Job, DLT, Notebook) 
        that populated this table.
        """
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    query = f"""
                    SELECT 
                        entity_type,
                        entity_id,
                        entity_run_id,
                        event_time,
                        entity_metadata.job_info.job_id as job_id,
                        entity_metadata.dlt_pipeline_info.dlt_pipeline_id as dlt_id,
                        entity_metadata.notebook_id as notebook_id
                    FROM system.access.table_lineage
                    WHERE LOWER(target_table_full_name) = LOWER('{table_name}')
                    AND entity_type IS NOT NULL
                    ORDER BY event_time DESC
                    LIMIT 1
                    """
                    cur.execute(query)
                    row = cur.fetchone()
                    if not row:
                        return None
                    
                    res = {
                        "type": row[0],
                        "id": row[1],
                        "run_id": row[2],
                        "event_time": str(row[3]),
                        "job_id": row[4],
                        "dlt_id": row[5],
                        "notebook_id": row[6],
                    }
                    
                    # Fetch detailed metadata (Name, Schedule, Path)
                    if res["job_id"]:
                        details = self._fetch_job_details(res["job_id"])
                        res["label"] = details["name"]
                        res["schedule"] = details["schedule"]
                        res["timezone"] = details["timezone"]
                        res["url"] = f"https://{host}/#job/{res['job_id']}"
                        
                        # Fetch path for notebook task if it exists
                        # Note: _fetch_job_details doesn't return tasks yet, 
                        # so I'll update it or just fetch it here.
                        headers = {"Authorization": f"Bearer {creds['token']}"}
                        j_url = f"https://{host}/api/2.1/jobs/get?job_id={res['job_id']}"
                        j_resp = requests.get(j_url, headers=headers, timeout=5)
                        if j_resp.status_code == 200:
                            j_data = j_resp.json()
                            for task in j_data.get("settings", {}).get("tasks", []):
                                nt = task.get("notebook_task")
                                if nt:
                                    res["notebook_path"] = nt.get("notebook_path")
                                    # Also try to get ID if missing
                                    if not res["notebook_id"]:
                                        try:
                                            i_url = f"https://{host}/api/2.0/workspace/get-status?path={res['notebook_path']}"
                                            i_resp = requests.get(i_url, headers=headers, timeout=2)
                                            if i_resp.status_code == 200:
                                                res["notebook_id"] = i_resp.json().get("object_id")
                                        except: pass
                                    break
                                    
                    elif res["dlt_id"]:
                        details = self._fetch_dlt_details(res["dlt_id"])
                        res["label"] = details["name"]
                        res["schedule"] = details["schedule"]
                        res["timezone"] = details["timezone"]
                        res["url"] = f"https://{host}/#pipelines/{res['dlt_id']}"
                        
                    elif res["notebook_id"]:
                        # Try to resolve path from ID (limited in DBX API, but let's try a scan or placeholder)
                        res["label"] = f"Manual Notebook Run"
                        res["schedule"] = "Manual Run"
                        res["url"] = f"https://{host}/#notebook/{res['notebook_id']}"
                        # In many cases, we might have seen this path in previous scans.
                        # For now, we'll label it.
                    else:
                        res["label"] = f"Process: {res['type']}"
                        res["schedule"] = "Unknown"
                        res["url"] = None
                        
                    return res
        except Exception as e:
            logger.warning(f"Failed to query upstream pipeline for {table_name}: {e}")
            
        # [FALLBACK] Search Jobs if UC is empty
        return self._search_jobs_fallback(table_name)

    def _search_jobs_fallback(self, table_name: str) -> Optional[Dict[str, Any]]:
        """Deep search Jobs for table name in SQL tasks."""
        try:
            creds = self._get_credentials()
            host = creds['host'].replace('https://', '').strip('/')
            headers = {"Authorization": f"Bearer {creds['token']}"}
            
            # List Jobs
            list_url = f"https://{host}/api/2.1/jobs/list"
            resp = requests.get(list_url, headers=headers, timeout=10)
            if resp.status_code != 200: return None
            
            jobs = resp.json().get("jobs", [])
            short_name = table_name.split('.')[-1].lower()
            
            for job in jobs:
                jid = job["job_id"]
                get_url = f"https://{host}/api/2.1/jobs/get?job_id={jid}"
                g_resp = requests.get(get_url, headers=headers, timeout=5)
                if g_resp.status_code != 200: continue
                
                data = g_resp.json()
                settings = data.get("settings", {})
                for task in settings.get("tasks", []):
                    # Check SQL tasks
                    sql_t = task.get("sql_task", {})
                    q_text = sql_t.get("query", {}).get("query_text", "").lower()
                    
                    # Check Notebook paths
                    nt = task.get("notebook_task", {})
                    nb_path = nt.get("notebook_path", "").lower()
                    
                    if short_name in q_text or short_name in nb_path:
                        schedule = settings.get("schedule", {})
                        
                        # Try to get notebook ID if possible
                        nb_id = "N/A"
                        try:
                            info_url = f"https://{host}/api/2.0/workspace/get-status?path={nt.get('notebook_path')}"
                            i_resp = requests.get(info_url, headers=headers, timeout=2)
                            if i_resp.status_code == 200:
                                nb_id = i_resp.json().get("object_id")
                        except: pass

                        return {
                            "type": "JOB",
                            "id": jid,
                            "label": settings.get("name"),
                            "notebook_id": nb_id,
                            "notebook_path": nt.get("notebook_path"),
                            "schedule": schedule.get("quartz_cron_expression", "On-Demand"),
                            "timezone": schedule.get("timezone_id", "UTC"),
                            "url": f"https://{host}/#job/{jid}"
                        }
        except Exception as e:
            logger.warning(f"Fallback job search failed for {table_name}: {e}")
        return None

    def get_downstream_pipelines(self, table_name: str) -> List[Dict[str, Any]]:
        """
        Queries Unity Catalog for all processes (Jobs, Notebooks) that 
        consume data from this table.
        """
        creds = self._get_credentials()
        host = creds['host'].replace('https://', '').strip('/')
        try:
            with sql.connect(
                                server_hostname=host.replace("https://", "").strip("/").replace("https://", "").strip("/"),
                http_path=creds["http_path"],
                access_token=creds["token"]
            ) as conn:
                with conn.cursor() as cur:
                    query = f"""
                    SELECT DISTINCT
                        entity_type,
                        entity_id,
                        entity_metadata.job_info.job_id as job_id,
                        entity_metadata.dlt_pipeline_info.dlt_pipeline_id as dlt_id,
                        entity_metadata.notebook_id as notebook_id
                    FROM system.access.table_lineage
                    WHERE LOWER(source_table_full_name) = LOWER('{table_name}')
                    AND entity_type IS NOT NULL
                    """
                    cur.execute(query)
                    rows = cur.fetchall()
                    
                    results = []
                    
                    def enrich_metadata(row):
                        res = {
                            "type": row[0],
                            "id": row[1],
                            "job_id": row[2],
                            "dlt_id": row[3],
                            "notebook_id": row[4],
                        }
                        
                        if res["job_id"]:
                            details = self._fetch_job_details(res["job_id"])
                            res["label"] = details["name"]
                            res["url"] = f"https://{host}/#job/{res['job_id']}"
                        elif res["dlt_id"]:
                            details = self._fetch_dlt_details(res["dlt_id"])
                            res["label"] = details["name"]
                            res["url"] = f"https://{host}/#pipelines/{res['dlt_id']}"
                        elif res["notebook_id"]:
                            res["label"] = f"Notebook: {res['notebook_id']}"
                            res["url"] = f"https://{host}/#notebook/{res['notebook_id']}"
                        else:
                            res["label"] = f"Process: {res['type']}"
                            res["url"] = None
                        return res

                    # Use parallel execution for metadata enrichment
                    with ThreadPoolExecutor(max_workers=5) as executor:
                        results = list(executor.map(enrich_metadata, rows))
                        
                    return results
        except Exception as e:
            logger.warning(f"Failed to query downstream pipelines for {table_name}: {e}")
            return []
