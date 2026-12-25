"""
Phase 7: Widget Rule Pipeline (Optimized with RAG)
Orchestrates all 5 stages end-to-end for a single widget's SQL → GE rules.
Includes a cost-effective Vector Cache lookup before AI generation.
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.core.config import get_settings
from app.services.platform.store_factory import get_secret_store
from app.services.kpi_service import KPIService
from app.services.ai_kpi_rule_generator import AIKPIRuleGenerator
from app.services.ge_rule_validator import GERuleValidator
from app.services.sql_metadata_extractor import SQLMetadataExtractor
from app.services.rule_cache_service import get_rule_cache_service

logger = logging.getLogger(__name__)


class WidgetRulePipeline:
    """
    5-Stage Pipeline: Widget SQL → Validated GE Rules

    Stage 0 (Optimization): Check Google Vector Store for similar cached rules.
    Stage 1: Extract SQL metadata (Gemini — parser mode)
    Stage 2: Hydrate real schema per table (INFORMATION_SCHEMA)
    Stage 3: Compute real statistics per table (MIN/MAX/PERCENTILE_APPROX)
    Stage 4: Generate GE rules (Gemini — generator mode)
    Stage 5: Validate rules (hallucination rejection / dedup / range checks) + Index Cache
    """

    def __init__(self, datasource: str, connection_id: str):
        self.datasource = datasource
        self.connection_id = connection_id
        from app.core.config import get_settings

        settings = get_settings()
        self.ai_gen = AIKPIRuleGenerator(
            getattr(settings, "databricks_ai_project", None) or "",
            getattr(settings, "databricks_ai_region", None) or "us-west-2",
        )
        self.sql_extractor = SQLMetadataExtractor(None, None)
        self.cache = get_rule_cache_service()

        creds = get_secret_store().load_secret(datasource, connection_id)
        if not creds:
            raise ValueError(f"No credentials for {datasource}/{connection_id}")

        from app.services.bi_connectors.databricks_lakeview import DatabricksLakeviewConnector
        host = creds.get("host") or creds.get("server_hostname")
        token = creds.get("token") or creds.get("access_token")
        self.kpi_service = KPIService(DatabricksLakeviewConnector(host, token))

    def run(
        self,
        widget_title: str,
        sql: str,
        dashboard_id: str,
        lineage_tables: list[str] | None = None,
        lineage_context: list[dict] | None = None,
        target_table: str | None = None,
        target_columns: list[str] | None = None,
        skip_profiling: bool = False,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        """
        Runs the full 5-stage pipeline for a single widget.
        """
        logger.info(f"WidgetRulePipeline: Starting for widget '{widget_title}' (skip_profiling={skip_profiling}, target={target_table}, cols={target_columns})")

        # 🚀 Stage 0: Optimal Search (Vector Cache)
        # Check if we have already analyzed this context before paying Gemini tokens.
        cached_rules = self.cache.find_similar_rules(sql_query=sql, widget_title=widget_title)
        if cached_rules:
             logger.info(f"RuleCache Hit: Reusing {len(cached_rules)} rules for {widget_title}")
             # If target_table is set, filter cached rules by table
             if target_table:
                 cached_rules = [r for r in cached_rules if r.get("source_table") == target_table]
             return self._complete_with_registry(
                 widget_title, cached_rules, lineage_tables or [], sql, created_by=created_by
             )

        # ── Stage 1: SQL Metadata Extraction ─────────────────────────────────
        if lineage_context:
            logger.info(f"Pipeline: Reusing Discover-Phase Lineage Context for '{widget_title}' (Stage 1 bypass)")
            source_tables = [l["table_name"] for l in lineage_context]
            columns_by_table = {l["table_name"]: l["columns"] for l in lineage_context}
            sql_meta = {"tables": source_tables, "columns_by_table": columns_by_table}
        else:
            logger.info(f"Pipeline: Running AI SQL Lineage Extraction for '{widget_title}'")
            sq_meta_raw = self.sql_extractor.extract(sql) if sql and sql.strip() else {}
            # Standardize source_tables key
            source_tables = sq_meta_raw.get("source_tables") or sq_meta_raw.get("tables") or []
            columns_by_table = self.sql_extractor.get_columns_by_table(sql) if sql else {}
            sql_meta = {**sq_meta_raw, "tables": source_tables, "columns_by_table": columns_by_table}

        # Targeted Generation Fix: If target_table is specified, ONLY analyze that table
        if target_table:
            logger.info(f"Pipeline: Targeted Generation Mode ACTIVE. Restricted to: {target_table}")
            source_tables = [target_table]
            
            # If target_columns are provided, use them exactly as the Blueprint
            if target_columns:
                 logger.info(f"Pipeline: Targeted Column Filter ACTIVE. Only: {target_columns}")
                 columns_by_table = {target_table: target_columns}
            else:
                # Ensure columns_by_table contains the right entry
                if target_table not in columns_by_table:
                    # Try case-insensitive lookup
                    for k, v in columns_by_table.items():
                        if k.lower() == target_table.lower():
                            columns_by_table = {target_table: v}
                            break
                    else:
                        columns_by_table = {target_table: []} # Fallback to schema summary discovery
                else:
                    columns_by_table = {target_table: columns_by_table[target_table]}

        if not source_tables and lineage_tables:
            source_tables = lineage_tables
            columns_by_table = {}

        if not source_tables:
            return {
                "widget_title": widget_title,
                "tables_profiled": [],
                "rules": [],
                "rejected_count": 0,
                "rejection_log": ["No source tables found"],
                "stage_1_metadata": sql_meta,
            }

        # ── Stage 2 + 3: Schema Hydration + Statistical Profiling ────────────
        enriched: dict[str, dict] = {}
        
        # IMPROVEMENT: Normalize AI names to Physical FQNs early
        # This prevents 'shadow' tables where AI suggests 'sales' but we have 'prod.gold.sales'
        physical_to_ai_map: dict[str, str] = {}
        for ai_t in columns_by_table.keys():
            ai_l = ai_t.lower().replace("`", "")
            matches = [pt for pt in source_tables if pt.lower() == ai_l or pt.lower().endswith("." + ai_l)]
            if matches:
                target = max(matches, key=len)
                physical_to_ai_map[target] = ai_t
                logger.info(f"Pipeline: Mapping AI table '{ai_t}' to physical '{target}'")

        with ThreadPoolExecutor(max_workers=5) as executor:
            def profile_table(t):
                # Retrieve normalized column list
                ai_key = physical_to_ai_map.get(t, t)
                t_cols = columns_by_table.get(ai_key)
                
                if not t_cols:
                    try:
                        # Pre-fetch schema summary to identify pillars
                        creds = get_secret_store().load_secret(self.datasource, self.connection_id)
                        from databricks import sql as db_sql
                        with db_sql.connect(server_hostname=creds.get("host") or creds.get("server_hostname"), http_path=creds.get("http_path"), access_token=creds.get("token") or creds.get("access_token")) as conn:
                            with conn.cursor() as cur:
                                schema = self.kpi_service._fetch_schema_summary(cur, t)
                                
                                # Priority: ID fields, Timestamp fields, Numeric Amounts, Status/Flags
                                priority_patterns = ['id', 'amount', 'total', 'revenue', 'price', 'quantity', 'date', 'time', 'status', 'type', 'category', 'flag']
                                pillars = []
                                for s in schema:
                                    col_name = s['col'].lower()
                                    if any(p in col_name for p in priority_patterns):
                                        pillars.append(s['col'])
                                
                                # Fallback if no pillars found, just use first 20 instead of 15
                                t_cols = pillars[:20] if pillars else [s['col'] for s in schema[:20]]
                                
                                # Phase 2.0: Force-seed with AI extracted columns (Blueprint Trust)
                                ai_key = physical_to_ai_map.get(t, t)
                                ai_cols = columns_by_table.get(ai_key) or []
                                if ai_cols:
                                    t_cols = list(set(t_cols + ai_cols))
                                    logger.info(f"Blueprint Seeding: Added {len(ai_cols)} AI columns to profile of {t}")

                                logger.info(f"Smart Fallback: Selected {len(t_cols)} columns for profiling of {t}")
                    except Exception as e:
                        logger.warning(f"Smart Fallback failed for {t}: {e}")
                        t_cols = None # Let fetch_table_context use its default slice

                return (t, self.kpi_service.fetch_table_context(t, self.datasource, self.connection_id, target_cols=t_cols, skip_profiling=skip_profiling))
            
            futures = {executor.submit(profile_table, t): t for t in source_tables}
            for future in as_completed(futures):
                try: table, ctx = future.result(); enriched[table] = ctx
                except Exception as e: logger.error(f"Fail {futures[future]}: {e}"); enriched[futures[future]] = {"table_name": futures[future], "schema_summary": [], "statistical_profiles": {}}

        # Validate extracted SQL metadata with real schema metadata before AI generation.
        sql_meta = self.sql_extractor.validate_with_schema_metadata(sql_meta, enriched)

        # ── Stage 4: Hybrid Rule Generation (Deterministic + Parallel AI) ────
        from app.services.ai_rule_generator import ProfileResult, generate_rules_from_profile
        
        business_ctx = {"dashboard_title": dashboard_id, "widget_titles": [widget_title], "sql_logic": ", ".join(sql_meta.get("filter_conditions", [])) or "Base query"}
        all_raw_rules: list[dict] = []
        
        # Helper to convert table_context to ProfileResult for deterministic gen
        def to_profile_result(ctx) -> ProfileResult:
            rows = ctx.get("total_row_count") or 1000
            cols = {}
            
            # Step A: Seed with all columns from Schema Summary (to ensure coverage even if stats fail)
            for s_col in ctx.get("schema_summary", []):
                col_name = s_col.get("col")
                if col_name:
                    cols[col_name] = {
                        "null_pct": 0,
                        "distinct_count": 0,
                        "distinct_ratio": 0,
                        "numeric_min": None,
                        "numeric_max": None,
                        "mean": None,
                        "sample_values": [],
                        "non_null_count": 0,
                        "is_nullable": s_col.get("nullable", True),
                        "type": s_col.get("type", "unknown")
                    }

            # Step B: Hydrate with real statistical profiles
            for col, stats in ctx.get("statistical_profiles", {}).items():
                if col not in cols:
                     cols[col] = {}
                
                cols[col].update({
                    "null_pct": stats.get("null_rate", 0),
                    "distinct_count": stats.get("distinct_count", 0),
                    "distinct_ratio": stats.get("distinct_count", 0) / rows if rows > 0 else 0,
                    "numeric_min": stats.get("min"),
                    "numeric_max": stats.get("max"),
                    "mean": stats.get("mean"),
                    "sample_values": stats.get("sample_values", []),
                    "non_null_count": stats.get("total_count", 0)
                })
            return ProfileResult(row_count=rows, columns=cols)

        # Execute Parallel AI + Deterministic Heuristics
        with ThreadPoolExecutor(max_workers=len(enriched) or 1) as ai_executor:
            def gen_for_table(t, ctx):
                try:
                    # 1. Deterministic Foundations (Fast/Accurate)
                    prof_res = to_profile_result(ctx)
                    deterministic_configs, _ = generate_rules_from_profile(
                        prof_res, table_name=t, created_by=created_by
                    )
                    table_rules = [r.model_dump(mode="json") for r in deterministic_configs]
                    for r in table_rules:
                        r["source_table"] = t
                        r["expectation_type"] = r.get("expectation") # Sync naming
                        
                        # Phase 2.0: Reason Promotion for Heuristic Rules
                        if not r.get("reason") and r.get("meta", {}).get("reason"):
                            r["reason"] = f"Deterministic: {r['meta']['reason'].replace('_', ' ').capitalize()}"

                    # 2. AI Intelligence (Intelligent/Deep)
                    # Normalize columns_by_table keys to lower for robust matching
                    norm_cols_by_table = {k.lower(): v for k, v in columns_by_table.items()}
                    target_cols = norm_cols_by_table.get(t.lower())
                    
                    ai_suggestions = self.ai_gen.generate_rules(
                        table_context=ctx, 
                        business_context=business_ctx, 
                        sql_metadata=sql_meta
                    )
                    for r in ai_suggestions: 
                        r["source_table"] = t
                        if created_by and str(created_by).strip() and not r.get("created_by"):
                            r["created_by"] = str(created_by).strip()
                        # Phase 2.0: Ensure AI suggestions also have reasoning visible
                        if not r.get("reason") and r.get("meta", {}).get("reason"):
                            r["reason"] = r["meta"]["reason"]
                    
                    # Merge (deduplicate by expectation+column handled by Validator)
                    return table_rules + ai_suggestions
                except Exception as e:
                    logger.error(f"Hybrid Generation failed for table {t}: {e}")
                    return []

            ai_futures = {ai_executor.submit(gen_for_table, t, ctx): t for t, ctx in enriched.items()}
            for f in as_completed(ai_futures):
                all_raw_rules.extend(f.result())

        # ── Stage 5: Validation + Protection Analysis + Cache Upsert ─────────
        # Build unified schema for cross-table validation
        unified_schema = {}
        for table_ctx in enriched.values():
            for col_meta in table_ctx.get("schema_summary", []):
                # Using lower keys for validator consistency
                unified_schema[col_meta["col"].lower()] = col_meta

        # Stage 5: Physical Casing Binding
        # Map AI suggestions to official database column casing to prevent execution errors
        bound_rules = []
        for rule in all_raw_rules:
            # Fix Main Column
            raw_col = rule.get("column")
            if raw_col:
                col_lookup = raw_col.lower()
                if col_lookup in unified_schema:
                    rule["column"] = unified_schema[col_lookup].get("col")
            
            # Fix Parameters (for multi-column rules)
            params = rule.get("parameters", {})
            if "column_list" in params:
                new_list = []
                for c in params["column_list"]:
                    c_lookup = c.lower()
                    if c_lookup in unified_schema:
                        new_list.append(unified_schema[c_lookup].get("col", c))
                    else:
                        new_list.append(c)
                params["column_list"] = new_list
            
            # Handle standard pair-column rules
            for param_key in ["column_A", "column_B", "column_index"]:
                if param_key in params:
                    c_val = params[param_key]
                    c_lookup = c_val.lower()
                    if c_lookup in unified_schema:
                        params[param_key] = unified_schema[c_lookup].get("col", c_val)

            rule["parameters"] = params
            
            # Phase 2.1: Flatten QueryExpectations 'assertion' for the UI
            if rule.get("expectation_type") == "QueryExpectations" and "assertion" in params:
                a = params["assertion"]
                if isinstance(a, dict):
                    mode = str(a.get("assertMode", "row_count")).replace("_", " ")
                    op = str(a.get("operator", "equals")).replace("_", " ")
                    val = str(a.get("expectedValue", "?"))
                    rule["assertion_text"] = f"Assert {mode} {op} {val}"
                    
                    # Also replace the parameter itself with a string to avoid [object Object] in generic UI renders
                    params["assertion"] = rule["assertion_text"]
                else:
                    rule["assertion_text"] = str(a)

            # Phase 2.1: Promote reason to top-level for UI visibility
            # Avoid overwriting AI reasons if they are already present and non-default
            meta = rule.get("meta", {})
            if meta and meta.get("reason") and (not rule.get("reason") or rule.get("reason") == "Profiling-Based"):
                if "ai_rule_generator" in meta.get("generated_by", ""):
                     rule["reason"] = f"Deterministic: {meta['reason'].replace('_', ' ').capitalize()}"
                else:
                     rule["reason"] = meta["reason"]
            
            if not rule.get("reason"):
                rule["reason"] = "Profiling-Based"
            
            bound_rules.append(rule)

        # Consolidate all columns from SQL for Blueprint Trust
        sql_columns = []
        for cols in columns_by_table.values():
            sql_columns.extend(cols)

        result = self._complete_with_registry(
            widget_title, 
            bound_rules, 
            list(enriched.keys()), 
            sql, 
            sql_meta=sql_meta, 
            unified_schema=unified_schema,
            sql_columns=sql_columns,
            created_by=created_by,
        )
        
        # Background Cache Upsert (Only on success)
        if result["rules"]:
             self.cache.upsert_to_cache(sql_query=sql, widget_title=widget_title, rules=result["rules"])

        return result

    def _complete_with_registry(
        self,
        widget_title,
        current_raw_rules,
        source_tables,
        sql,
        sql_meta=None,
        unified_schema=None,
        sql_columns=None,
        created_by: str | None = None,
    ) -> dict:
        """Helper to unify cross-referencing with registry (Step 5 logic)."""
        import uuid
        from app.services.platform.store_factory import get_config_store
        from app.core.config import get_settings
        
        env = get_settings().environment.value
        all_existing_rules: list[dict] = []
        for table in source_tables:
            cfg = get_config_store().get_table_config(env, self.datasource, table)
            if cfg and "config_json" in cfg:
                all_existing_rules.extend(cfg["config_json"].get("rules", []))

        # Build schema for type validation
        if not unified_schema:
             # In a cache hit, we might skip the metadata extraction entirely, but we need schema
             # for validation. In a POC we'll assume valid, but real system needs a light hydration.
             unified_schema = {} 

        validator = GERuleValidator(actual_schema=unified_schema, existing_rules=all_existing_rules, sql_columns=sql_columns)
        valid_candidates, rejection_log = validator.validate(current_raw_rules)

        # Assign unique IDs for stable frontend selection
        for r in valid_candidates:
            if not r.get("rule_id"):
                r["rule_id"] = str(uuid.uuid4())

        actor = (created_by or "").strip()
        if actor:
            for r in valid_candidates:
                if isinstance(r, dict) and not r.get("created_by"):
                    r["created_by"] = actor

        # We return all rules, but flag them as duplicates if they already exist in the registry
        new_count = len([r for r in valid_candidates if r.get("status") == "NEW"])
        duplicate_count = len([r for r in valid_candidates if r.get("status") == "DUPLICATE"])
        similar_count = len([r for r in valid_candidates if r.get("status") == "SIMILAR"])

        return {
            "widget_title": widget_title,
            "tables_profiled": source_tables,
            "rules": valid_candidates, # Return all, frontend handles filtering/UI
            "rejection_log": rejection_log,
            "stage_1_metadata": sql_meta or {},
            "insights": {
                "coverage_gap": new_count,
                "protection_already_in_place": duplicate_count,
                "similar_rules_found": similar_count,
                "performance": "retrieved from google vector store" if not sql_meta else "full ai generation"
            }
        }
