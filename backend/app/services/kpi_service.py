import logging
import re
import concurrent.futures
from typing import Any, Dict, List, Set, Tuple
from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
from app.services.ai_rule_generator import generate_rules_from_profile, get_summary_provider
from app.services.platform.store_factory import get_secret_store

from databricks import sql # type: ignore


logger = logging.getLogger(__name__)

class KPIService:
    """
    Orchestrator for KPI Dashboard Validation.
    Handles:
    - Table Extraction from BI SQL
    - Importance Ranking
    - AI Rule Generation (Injected context)
    """

    def __init__(self, connector: DatabricksLakeviewConnector):
        self.connector = connector
        self._context_cache: Dict[str, Dict[str, Any]] = {} # Cache keyed by table_name + cols_hash

    def _extract_lineage_from_sql(self, sql: str) -> Dict[str, Set[str]]:
        """
        Senior-level SQL parser that attributes columns to their specific parent tables
        using alias tracking and prefix heuristics.
        """
        table_to_columns = {}
        if not sql:
            return {}
            
        sql_clean = re.sub(r"--.*", "", sql)
        sql_clean = re.sub(r"/\*.*?\*/", "", sql_clean, flags=re.DOTALL)
        # STRIP STRINGS: Prevent 'Speedy Express' from being misidentified as columns
        sql_clean = re.sub(r"'.*?'", " ", sql_clean)
        sql_clean = sql_clean.replace("\n", " ").replace("\t", " ")

        # 1. Map Aliases to Table Names
        alias_map = {} # { alias: table_full_name }
        
        # Senior pattern: identifiers after FROM/JOIN, terminated by keywords, spaces, or semicolons
        from_matches = re.findall(r"(?i)(?:FROM|JOIN)\s+([a-zA-Z0-9_\.`\-,\s]+?)(?:\bWHERE\b|\bGROUP\b|\bORDER\b|\bLIMIT\b|\bINNER\b|\bLEFT\b|\bRIGHT\b|\bJOIN\b|\bON\b|\bUNION\b|\bALL\b|\bEXCEPT\b|\bSELECT\b|--|\)|;|$)", sql_clean)
        
        for m in from_matches:
            # Handle multiple tables in comma-separated FROM
            for block in m.split(","):
                parts = block.strip().split()
                if not parts: continue
                
                table_fqn = parts[0].strip("`")
                # Loosened: accept local table names even without a dot (default schema context)
                if table_fqn:
                    if table_fqn not in table_to_columns:
                        table_to_columns[table_fqn] = set()
                    
                    if len(parts) > 1:
                        # Extract alias if present (handling 'AS' keyword)
                        alias = parts[-1].lower()
                        potential_alias = parts[-2].lower() if len(parts) > 2 else None
                        
                        if alias not in ["as", "on", "where", "group", "order", "limit", "inner", "left", "right", "join", "union", "all"]:
                            alias_map[alias] = table_fqn
                        elif potential_alias and potential_alias == "as":
                             alias_map[alias] = table_fqn

        # 2. Extract and Attribute Columns
        col_potential_parts = []
        col_potential_parts.extend(re.findall(r"(?i)SELECT\s+(.*?)\s+FROM", sql_clean))
        col_potential_parts.extend(re.findall(r"(?i)WHERE\s+(.*?)\s+(?:\bGROUP\b|\bORDER\b|\bLIMIT\b|\bUNION\b|;|$)", sql_clean))
        col_potential_parts.extend(re.findall(r"(?i)GROUP\s+BY\s+(.*?)\s+(?:\bORDER\b|\bLIMIT\b|\bHAVING\b|\bUNION\b|;|$)", sql_clean))
        col_potential_parts.extend(re.findall(r"(?i)ON\s+(.*?)\s+(?:\bWHERE\b|\bGROUP\b|\bORDER\b|\bINNER\b|\bLEFT\b|\bRIGHT\b|\bJOIN\b|\bLIMIT\b|$)", sql_clean))

        sql_keywords = {
            "SELECT", "FROM", "WHERE", "GROUP", "BY", "ORDER", "LIMIT", "JOIN", "ON", "AND", "OR", "IN", "IS", "NOT", "NULL",
            "CASE", "WHEN", "THEN", "ELSE", "END", "CAST", "AS", "DISTINCT", "UNION", "ALL", "SUM", "COUNT", "AVG", "MAX", "MIN",
            "COALESCE", "CONCAT", "ROUND", "TRUNC", "DATE", "EXTRACT", "YEAR", "MONTH", "DAY", "INTERVAL", "OVER", "PARTITION",
            "WITH", "VALUES", "INFORMATION_SCHEMA", "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS", "HAVING", "LIKE", "BETWEEN"
        }

        # Table prefixes common in many schemas
        prefix_to_table = {
            "o_": "orders",
            "l_": "lineitem",
            "c_": "customer",
            "p_": "part",
            "s_": "supplier",
            "n_": "nation",
            "r_": "region"
        }

        for m in col_potential_parts:
            tokens = re.findall(r"[`a-zA-Z_][a-zA-Z0-9_\.]*`?", m)
            for t in tokens:
                clean_token = t.strip("`").lower()
                if not clean_token or len(clean_token) < 2 or clean_token.upper() in sql_keywords: continue
                if any(x.isdigit() for x in clean_token[:1]): continue 

                attributed_table = None
                base_col = clean_token

                if "." in clean_token:
                    parts = clean_token.split(".")
                    alias_candidate = parts[0]
                    if alias_candidate in alias_map:
                        attributed_table = alias_map[alias_candidate]
                    base_col = parts[-1]
                else:
                    for prefix, table_hint in prefix_to_table.items():
                        if clean_token.startswith(prefix):
                            match = next((t for t in table_to_columns.keys() if table_hint in t.lower()), None)
                            if match:
                                attributed_table = match
                                break
                
                if attributed_table:
                    table_to_columns[attributed_table].add(base_col)
                elif len(table_to_columns) == 1:
                    # Fallback: If only one table exists in the query, attribute column to it
                    single_table = list(table_to_columns.keys())[0]
                    table_to_columns[single_table].add(base_col)

        # 3. Aggregate-Only Fallback
        # If a table was found but no BUSINESS columns were attributed to it, 
        # and the SQL contains global aggregations, attribute [Record Count].
        has_aggregates = any(agg in sql_clean.upper() for agg in ["COUNT(*)", "COUNT(1)", "SUM(", "AVG("])
        for t, cols in table_to_columns.items():
            if not cols and has_aggregates:
                cols.add("[Record Count]")

        return table_to_columns


    async def analyze_dashboard(self, dashboard_id: str) -> Dict[str, Any]:
        """
        Analyzes a dashboard and ranks the widgets based on business impact,
        revealing the data lineage for each widget.
        """
        raw_res = await self.connector.extract_full_metadata(dashboard_id)
        metadata = raw_res.get("widgets", [])
        dashboard_title = raw_res.get("title", "Untitled Dashboard")
        
        widgets_raw = []
        global_table_stats = set()
        
        # 3. Parallel AI Analysis
        from app.services.sql_metadata_extractor import SQLMetadataExtractor
        from app.core.gcp_config import get_gcp_settings
        settings = get_gcp_settings()
        extractor = SQLMetadataExtractor(settings.gcp_project_id, settings.gcp_region)

        def process_widget(w_meta):
            try:
                # 1. Determine Impact Score
                impact_score = 1
                w_type = (w_meta.get("type") or "unknown").lower()
                if w_type in ["pivot", "metric", "indicator", "kpi", "counter"]:
                    impact_score = 3
                
                # 2. Extract Lineage using AI for Precision
                table_to_cols_mapping = {}
                sql_queries = w_meta.get("sql_queries", [])
                
                for sql in sql_queries:
                    # Upgrade to AI-Driven Extraction
                    ai_meta = extractor.extract(sql)
                    cols_by_table = ai_meta.get("columns_by_table", {})
                    
                    for t, cols in cols_by_table.items():
                        if t not in table_to_cols_mapping:
                            table_to_cols_mapping[t] = set()
                        table_to_cols_mapping[t].update(cols)
                
                lineage_list = []
                total_tables = 0
                total_columns = 0
                
                for table_name, columns in table_to_cols_mapping.items():
                    total_tables += 1
                    total_columns += len(columns)
                    lineage_list.append({
                        "table_name": table_name,
                        "columns": sorted(list(columns))
                    })
                    
                return {
                    "widget_id": w_meta.get("widget_id"),
                    "title": w_meta.get("title") or "Untitled Widget",
                    "type": w_type,
                    "impact_score": impact_score,
                    "lineage": lineage_list,
                    "total_tables": total_tables,
                    "total_columns": total_columns,
                    "dataset_ids": w_meta.get("datasets", []),
                    "sql": " UNION ALL ".join(sql_queries),
                }
            except Exception as e:
                logger.error(f"Error processing widget {w_meta.get('title')}: {e}")
                return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            results = list(executor.map(process_widget, metadata))
            widgets = [r for r in results if r is not None]
            
        # Collect global stats from parallel results
        for w in widgets:
            for l in w["lineage"]:
                global_table_stats.add(l["table_name"])

        # Rank widgets by impact score DESC
        widgets.sort(key=lambda x: x["impact_score"], reverse=True)

        return {
            "dashboard_id": dashboard_id,
            "dashboard_title": dashboard_title,
            "total_widgets": len(metadata),
            "widgets": widgets,
            "total_tables_found": len(global_table_stats),
            "top_tables_count": len(global_table_stats)
        }



    def fetch_table_context(
        self,
        table_name: str,
        datasource: str,
        connection_id: str,
        target_cols: List[str] | None = None,
        skip_profiling: bool = False
    ) -> Dict[str, Any]:
        """
        Phase 2+3: Enterprise-grade table context with lightweight statistical profiling.
        - Uses INFORMATION_SCHEMA for rich schema metadata (nullability, type, comments).
        - Profiles only widget-relevant columns (target_cols) to avoid N+1 overhead.
        - Computes compact aggregates (row count/nulls/min/max/mean/approx distinct).
        - Uses sampling for very large tables to keep response fast.
        """
        ds_norm = (datasource or "").strip().lower()
        if ds_norm in ("bigquery", "bq"):
            from app.services.lineage.extractors.bigquery_table_context import fetch_bigquery_table_context

            return fetch_bigquery_table_context(
                table_name,
                connection_id,
                target_cols=target_cols,
                skip_profiling=skip_profiling,
            )

        # Cache check
        cache_key = f"{table_name}_{hash(tuple(sorted(target_cols or [])))}"
        if cache_key in self._context_cache:
            logger.info(f"ContextCache Hit for {table_name}")
            return self._context_cache[cache_key]

        creds = get_secret_store().load_secret(datasource, connection_id)
        if not creds:
            raise Exception("Credentials not found")

        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        http_path = creds.get("http_path")

        NUMERIC_TYPES = {"int", "bigint", "smallint", "tinyint", "long", "double", "float", "decimal", "numeric"}
        is_dbx_sql = ds_norm in ("databricks", "bi_databricks_dashboards")

        # --- NEW: Unity Catalog REST API Fallback (Primary Discovery) ---
        # REST API is often more reliable than SQL INFORMATION_SCHEMA in restricted environments
        schema_sum = []
        if is_dbx_sql:
            try:
                from app.services.databricks_api import get_unity_catalog_table_schema_rest
                logger.info(f"Attempting Unity Catalog REST discovery for {table_name}")
                rest_res = get_unity_catalog_table_schema_rest(creds, table_name)
                if rest_res and rest_res.get("columns_details"):
                    schema_sum = [
                        {
                            "col": c["name"],
                            "type": c["type"],
                            "nullable": True, # REST API returns basic schema
                            "comment": "Fetched via REST API"
                        }
                        for c in rest_res["columns_details"]
                    ]
                    logger.info(f"REST API found {len(schema_sum)} columns for {table_name}")
            except Exception as re:
                logger.warning(f"REST API discovery FAILED for {table_name}: {re}")

        if schema_sum:
            # Short-circuit: If REST worked
            logger.info(f"Preserving REST-discovered schema for {table_name}")
            if skip_profiling:
                logger.info(f"Instant Return: skip_profiling is True for {table_name}")
                return {
                    "table_name": table_name,
                    "schema_summary": schema_sum,
                    "statistical_profiles": {},
                    "total_row_count": 0,
                    "profile_skipped": True
                }

        if skip_profiling and is_dbx_sql:
            # If we reached here, REST failed. But if skip_profiling is True, 
            # we should avoid the heavy SQL profiling connection if possible.
            # However, we still need to TRY the SQL Discovery for metadata if REST failed.
            pass

        try:
            with sql.connect(
                server_hostname=host,
                http_path=http_path,
                access_token=token
            ) as conn:
                with conn.cursor() as cur:
                    # Handle backticks and quoting for FQN (catalog.schema.table)
                    # We ensure each part is individually backticked for Unity Catalog stability.
                    clean_parts = table_name.replace("`", "").replace('"', "").split(".")
                    quoted_table_name = ".".join([f"`{p}`" for p in clean_parts])
                    
                    if not schema_sum:
                        # Proceed to SQL Discovery if REST failed or returned nothing
                        if len(clean_parts) == 3:
                            catalog, schema, tbl = clean_parts
                        elif len(clean_parts) == 2:
                            catalog = "hive_metastore"
                            schema, tbl = clean_parts
                        else:
                            catalog = "hive_metastore"
                            schema = "default"
                            tbl = clean_parts[0]

                        # Use the 'system' catalog as primary metadata source for Unity Catalog stability
                        schema_query = f"""
                            SELECT column_name, data_type, is_nullable, comment
                            FROM system.information_schema.columns
                            WHERE LOWER(table_catalog) = '{catalog.lower()}'
                              AND LOWER(table_schema) = '{schema.lower()}' 
                              AND LOWER(table_name) = '{tbl.lower()}'
                            ORDER BY ordinal_position
                        """
                        logger.debug(f"Executing System Schema Query: {schema_query}")
                        try:
                            cur.execute(schema_query)
                            schema_rows = cur.fetchall()
                            schema_sum = [
                                {"col": r[0], "type": r[1], "nullable": r[2] == "YES", "comment": r[3]}
                                for r in schema_rows
                            ]
                            logger.info(f"INFORMATION_SCHEMA found {len(schema_sum)} columns for {table_name}")
                        except Exception as e:
                            error_msg = str(e)
                            # Detect common Databricks limits
                            if "Quota" in error_msg or "Limit" in error_msg or "429" in error_msg:
                                logger.error(f"DATABRICKS LIMIT HIT for {table_name}: {error_msg}")
                                # Stop immediately if it's a limit issue
                                return {"table_name": table_name, "error": f"Databricks Resource Limit: {error_msg}"}
                                
                            logger.warning(f"SYSTEM.INFORMATION_SCHEMA FAILED for {table_name}: {e}. Trying Catalog-local schema...")
                            
                            # Fallback to catalog-local information_schema
                            try:
                                local_query = f"""
                                    SELECT column_name, data_type, is_nullable, comment
                                    FROM `{catalog}`.information_schema.columns
                                    WHERE LOWER(table_schema) = '{schema.lower()}' 
                                      AND LOWER(table_name) = '{tbl.lower()}'
                                    ORDER BY ordinal_position
                                """
                                cur.execute(local_query)
                                schema_rows = cur.fetchall()
                                schema_sum = [
                                    {"col": r[0], "type": r[1], "nullable": r[2] == "YES", "comment": r[3]}
                                    for r in schema_rows
                                ]
                            except Exception as local_e:
                                logger.warning(f"Catalog-local INFORMATION_SCHEMA also FAILED: {local_e}")
                                schema_sum = []

                    # Fallback if INFORMATION_SCHEMA is empty or restricted
                    if len(schema_sum) < 1:
                        logger.info(f"Triggering DESCRIBE TABLE fallback for {table_name}")
                        # Properly quote 3-part name for the DESCRIBE command
                        quoted_parts = [f"`{p.replace('`', '')}`" for p in clean_parts]
                        quoted_table = ".".join(quoted_parts)
                        
                        try:
                            # Try DESCRIBE first as it is standard
                            cur.execute(f"DESCRIBE {quoted_table}")
                            rows = cur.fetchall()
                            schema_sum = [
                                {"col": r[0], "type": r[1], "nullable": True, "comment": r[2] if len(r) > 2 else None} 
                                for r in rows if r[0] and not r[0].startswith("#") # Skip partition info
                            ]
                            logger.info(f"DESCRIBE found {len(schema_sum)} columns for {table_name}")
                        except Exception as de:
                            error_msg = str(de)
                            if "Quota" in error_msg or "Limit" in error_msg or "429" in error_msg:
                                return {"table_name": table_name, "error": f"Databricks Resource Limit: {error_msg}"}
                                
                            logger.warning(f"DESCRIBE FAILED for {table_name}: {de}. Trying SHOW COLUMNS...")
                            try:
                                # SHOW COLUMNS is the most primitive/resilient way to get column names in Spark/Databricks
                                cur.execute(f"SHOW COLUMNS FROM {quoted_table}")
                                col_rows = cur.fetchall()
                                schema_sum = [
                                    {"col": r[0], "type": "string", "nullable": True, "comment": "Discovered via SHOW COLUMNS"} 
                                    for r in col_rows if r[0]
                                ]
                                logger.info(f"SHOW COLUMNS found {len(schema_sum)} columns for {table_name}")
                            except Exception as sce:
                                error_msg_sce = str(sce)
                                if "Quota" in error_msg_sce or "Limit" in error_msg_sce or "429" in error_msg_sce:
                                    return {"table_name": table_name, "error": f"Databricks Resource Limit: {error_msg_sce}"}
                                logger.error(f"SHOW COLUMNS ALSO FAILED for {table_name}: {sce}")
                                schema_sum = []

                    # Phase 2.1: Ghost Schema Fallback (Tertiary Discovery)
                    # If physical discovery failed completely, we trust the AI-extracted SQL columns (target_cols).
                    if not schema_sum and target_cols:
                        logger.warning(f"Metadata Blackout: Physical discovery failed for {table_name}. Implementing Ghost Schema from SQL Blueprint.")
                        schema_sum = [
                            {"col": tc, "type": "string", "nullable": True, "comment": "SQL-extracted Ghost Column"} 
                            for tc in target_cols
                        ]

                    # Build a lookup: col_name.lower() -> actual_col_name
                    # This handles cases where AI suggests 'price' but DB has 'PRICE'
                    type_lookup: Dict[str, str] = {c["col"]: c["type"] for c in schema_sum}
                    case_map: Dict[str, str] = {c["col"].lower(): c["col"] for c in schema_sum}
                    
                    # ── Phase 3: Statistical Profiling (High Performance Batching) ────
                    raw_cols_to_profile = target_cols if target_cols else [c["col"] for c in schema_sum[:12]]
                    cols_to_profile = [case_map.get(rc.lower()) for rc in raw_cols_to_profile if case_map.get(rc.lower())]

                    if not cols_to_profile:
                        return {
                            "table_name": table_name,
                            "schema_summary": schema_sum,
                            "statistical_profiles": {},
                            "total_row_count": 0,
                            "privacy_level": "ZERO-DATA-PROFILED"
                        }

                    # PHASE 2.1: BLAZING SPEED PROFILING (Stage 3 Hardening)
                    # Instead of full-table scans or 5% samples, we use a fixed 2000-row sample subquery
                    # to match the 2-second experience of CSV rule suggestions.
                    # We also use a light-weight row count first.
                    try:
                        cur.execute(f"SELECT COUNT(*) FROM {quoted_table_name}")
                        row_count_res = cur.fetchone()
                        total_row_count = int(row_count_res[0]) if row_count_res and row_count_res[0] is not None else 0
                    except Exception as ce:
                        logger.warning(f"Row count fetch failed for {quoted_table_name}: {ce}")
                        total_row_count = 0

                    # Use a LIMIT 2000 subquery for the aggregate stats to ensure speed
                    sample_subquery = f"(SELECT * FROM {quoted_table_name} LIMIT 2000)"

                    # Build one compact aggregate query for profiled columns.
                    stats_parts: List[str] = ["COUNT(*) AS _profiled_rows"]
                    for col in cols_to_profile:
                        col_type_lower = type_lookup.get(col, "").lower()
                        is_numeric = any(nt in col_type_lower for nt in NUMERIC_TYPES)

                        stats_parts.append(f"COUNT(`{col}`) AS count_{col}")
                        stats_parts.append(f"APPROX_COUNT_DISTINCT(`{col}`) AS dist_{col}")
                        stats_parts.append(f"COUNT_IF(`{col}` IS NULL) AS nulls_{col}")

                        if is_numeric:
                            stats_parts.append(f"MIN(`{col}`) AS min_{col}")
                            stats_parts.append(f"MAX(`{col}`) AS max_{col}")
                            stats_parts.append(f"AVG(`{col}`) AS mean_{col}")
                        else:
                            # Batch samples for non-numeric columns using subqueries (Fast 1-trip sample)
                            sub = (
                                f"(SELECT collect_list(v) FROM (SELECT DISTINCT `{col}` AS v "
                                f"FROM {sample_subquery} AS s WHERE `{col}` IS NOT NULL LIMIT 5))"
                            )
                            stats_parts.append(f"{sub} AS samples_{col}")

                    try:
                        stats_sql = f"SELECT {', '.join(stats_parts)} FROM {sample_subquery} AS sample_root"
                        logger.info(f"Executing batch profiling SQL for {table_name}...")
                        cur.execute(stats_sql)
                        stats_row = cur.fetchone()
                    except Exception as pe:
                        logger.error(f"!!! Batch Profiling Failed for {table_name}: {pe}")
                        return {
                            "table_name": table_name,
                            "schema_summary": schema_sum,
                            "statistical_profiles": {},
                            "total_row_count": total_row_count,
                            "profile_error": str(pe)
                        }
                    profiled_row_count = int(stats_row[0]) if stats_row and stats_row[0] is not None else 0

                    # Parse the flat result row back into per-column dicts
                    profiles: Dict[str, Any] = {}
                    if stats_row:
                        idx = 1 # Skip total_row_count at [0]
                        for col in cols_to_profile:
                            col_type_lower = type_lookup.get(col, "").lower()
                            is_numeric = any(nt in col_type_lower for nt in NUMERIC_TYPES)
                            
                            total_count = stats_row[idx] or 0
                            entry: Dict[str, Any] = {
                                "total_count":    total_count,
                                "distinct_count": stats_row[idx + 1] or 0,
                                "null_count":     stats_row[idx + 2] or 0,
                                "null_rate":      round(stats_row[idx + 2] / profiled_row_count, 4) if profiled_row_count > 0 else 0,
                            }
                            idx += 3

                            if is_numeric:
                                entry["min"] = float(stats_row[idx])     if stats_row[idx] is not None else None
                                entry["max"] = float(stats_row[idx + 1]) if stats_row[idx + 1] is not None else None
                                entry["mean"] = float(stats_row[idx + 2]) if stats_row[idx + 2] is not None else None
                                idx += 3
                            else:
                                # Samples already fetched in the mega-query
                                entry["sample_values"] = stats_row[idx] or []
                                idx += 1

                            profiles[col] = entry

                    res = {
                        "table_name":           table_name,
                        "schema_summary":        schema_sum,
                        "statistical_profiles":  profiles,
                        "total_row_count":       total_row_count,
                        "profiled_row_count":    profiled_row_count,
                        "sampling_enabled":      use_sampling,
                        "privacy_level":         "ZERO-DATA-PROFILED",
                        "profiled_columns":      cols_to_profile,
                    }
                    self._context_cache[cache_key] = res
                    return res

        except Exception as e:
            logger.error(f"Error fetching table profile for {table_name}: {e}")
            if schema_sum:
                logger.warning(f"Returning partial metadata (schema only) for {table_name} due to profiling failure.")
                return {
                    "table_name": table_name,
                    "schema_summary": schema_sum,
                    "statistical_profiles": {},
                    "error": f"Profiling failed, returned schema only: {str(e)}",
                    "partial": True
                }
            return {"table_name": table_name, "error": str(e)}


