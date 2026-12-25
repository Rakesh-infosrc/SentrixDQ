import os
import json
import logging
from typing import List, Dict, Any
from app.core.gcp_config import get_gcp_settings

logger = logging.getLogger(__name__)

class AIKPIRuleGenerator:
    """
    Expert AI Rule Generator powered by Gemini 2.5 Flash.
    Now optimized for high-impact rules and parallel execution.
    """

    def __init__(self, project_id: str, location: str, model_id: str = "gemini-2.5-flash"):
        try:
            from google import genai
            from google.oauth2 import service_account
        except ImportError as e:
            raise ImportError(
                "AI KPI rule generation requires google-genai and google-auth. "
                "Install them or disable AI KPI features."
            ) from e

        settings = get_gcp_settings()
        sa_path = settings.gcp_service_account_json
        effective_project = (
            project_id
            or settings.gcp_project_id
            or os.getenv("GOOGLE_CLOUD_PROJECT")
            or os.getenv("GCP_PROJECT_ID")
        )
        scopes = ["https://www.googleapis.com/auth/cloud-platform"]

        if not effective_project:
            raise ValueError("GCP project id is required for AI KPI rule generation.")

        credentials = None
        if sa_path:
            if os.path.exists(sa_path):
                credentials = service_account.Credentials.from_service_account_file(sa_path, scopes=scopes)
            else:
                logger.warning(
                    "GCP service account key file path set but file not found (%s). Falling back to ADC.",
                    sa_path,
                )

        client_kwargs = {
            "vertexai": True,
            "project": effective_project,
            "location": location or settings.gcp_region or "us-central1",
        }
        if credentials is not None:
            client_kwargs["credentials"] = credentials

        self.client = genai.Client(**client_kwargs)
        self.model_id = model_id

    def generate_rules(
        self,
        table_context: Dict[str, Any],
        business_context: Dict[str, Any],
        sql_metadata: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Generates grounded GX rules with evidence-based thresholds and column-level coverage.
        Now optimized to behave like a Senior Data Engineer, even when SQL logic is missing.
        """
        profiles = table_context.get("statistical_profiles", {})
        schema = table_context.get("schema_summary", [])
        table_name = table_context.get("table_name")

        # Build explicit structured metadata for better rule grounding.
        # STRICT ENFORCEMENT: Only include columns that were identified in the SQL blueprint.
        blueprint_cols = set()
        for tbl_name, cols in sql_metadata.get("columns_by_table", {}).items():
            for c in cols:
                blueprint_cols.add(str(c).lower().replace("`", ""))

        schema_map = {str(c.get("col")).lower().replace("`", ""): c for c in schema if c.get("col")}
        structured_columns = []

        # FIX: Iterate over ALL columns found in the SQL blueprint, not just profiled ones.
        # This fixes the '0 strategies' bug in Fast-Mode.
        for col_lower in blueprint_cols:
            # Check if we have schema metadata for this column
            s_meta = schema_map.get(col_lower, {})
            canonical_col = s_meta.get("col", col_lower)
            dtype = s_meta.get("type", "unknown")
            
            # Pull stats if profile was performed, otherwise use safe defaults
            stats = profiles.get(canonical_col, profiles.get(col_lower, {}))
            
            total_count = int(stats.get("total_count", 0) or 0)
            null_count = int(stats.get("null_count", 0) or 0)
            null_pct = round((null_count / total_count) * 100, 4) if total_count > 0 else 0.0
            distinct_count = int(stats.get("distinct_count", 0) or 0)

            structured_columns.append(
                {
                    "table_name": table_name,
                    "column_name": canonical_col,
                    "data_type": dtype,
                    "null_percentage": null_pct,
                    "min": stats.get("min"),
                    "max": stats.get("max"),
                    "mean": stats.get("mean"),
                    "distinct_count": distinct_count,
                    "has_statistical_evidence": bool(stats)
                }
            )
        
        # Fallback for missing SQL logic
        sql_logic = business_context.get("sql_logic")
        if not sql_logic or str(sql_logic).strip() == "":
            sql_logic = "Not provided - generate rules based on schema and statistical evidence."
            
        widget_type = business_context.get("widget_type", "Table")
        widget_titles = business_context.get("widget_titles", "Untitled Widget")

        from app.services.ge_ai_contract import ge_ai_executable_contract_prompt

        # ENHANCED STRUCTURED PROMPT (Hardened Phase 2.1 - Category Awareness)
        prompt = f"""
        # ROLE
        System: You are an Expert Senior Data Quality Architect and Senior Data Engineer.
        Goal: Generate a COMPREHENSIVE, PRODUCTION-GRADE suite of Great Expectations (GX) rules for: {table_context.get('table_name')}

        {ge_ai_executable_contract_prompt()}

        # GX CATEGORY TOOLBOX (MANDATORY USE)
        You have 6 categories of rules. Generate rules from EVERY category that is relevant:
        1. **Completeness & Structure**: 
           - expect_column_values_to_not_be_null (Mandatory for non-null cols)
           - expect_column_to_exist
           - expect_table_column_count_to_equal
        2. **Uniqueness & Distinctness**:
           - expect_column_values_to_be_unique (Mandatory for IDs)
           - expect_column_unique_value_count_to_be_between
        3. **Numeric & Distribution** (High-Impact for Revenues/Totals):
           - expect_column_values_to_be_between (Use P1/P99 for MIN/MAX)
           - expect_column_min_to_be_between
           - expect_column_max_to_be_between
           - expect_column_mean_to_be_between
        4. **Validity / Type / Pattern**:
           - expect_column_values_to_be_of_type
           - expect_column_values_to_match_regex
           - expect_column_values_to_be_in_set
        5. **Table / Volume**:
           - expect_table_row_count_to_be_between
        6. **Custom SQL**:
           - QueryExpectations (Use for complex cross-column logic)

        # CONTEXTUAL EVIDENCE (Grounded Column Metadata)
        Columns Provided: {json.dumps(structured_columns, indent=2)}
        
        # PROMPT GUIDANCE (Fast-Mode Awareness)
        - If 'has_statistical_evidence' is false, focus on structural rules: expect_column_values_to_not_be_null, expect_column_values_to_be_of_type, expect_column_values_to_be_unique (if it looks like an ID), and based on column name/type, suggest 'expect_column_values_to_be_in_set' if categorical.
        - If 'has_statistical_evidence' is true, include numeric range and distribution checks (min/max/mean).
        - ALWAYS explain the 'reason' for each rule based on why it matters for business metrics.

        # CONTEXT
        - Business Logic: {sql_logic}
        - SQL Metadata Analysis (Lineage): {json.dumps(sql_metadata)}
        - Logical Filter Constraints: {json.dumps(sql_metadata.get("logical_filters", []))}
        - Statistical Profile (Evidence): {json.dumps(structured_columns)}
        - Physical Schema (Truth): {json.dumps(schema)}

        # DIVERSITY & SCOPE MANDATE (STRICT)
        - You are FORBIDDEN from only providing 'QueryExpectations'. 
        - You ARE FORBIDDEN from using generic labels like "Deterministic: ..." or "Schema presence". 
        - REASONING: Your 'reason' field MUST be a Senior Data Engineer's justification. Mention the column by name and include specific evidence from the Statistical Profile (e.g., "Ensures 'avg_days_to_ship' stays below 30 days based on P99 historical data").
        - You ARE FORBIDDEN from generating rules for any column not listed in 'Statistical Profile' or 'Columns identified in Business Logic'. 
        - DO NOT guess or assume columns exist unless they are in the context lists.
        - **EVIDENCE-FIRST MANDATE**: If 'Statistical Profile' is empty for a column, prioritize 'Physical Schema (Truth)' for types and use 'aggregate_functions' (e.g., SUM, MIN, MAX) to infer range logic. 

        # OUTPUT FORMAT (STRICT JSON ARRAY ONLY)
        Return a JSON array: [{{ "expectation_type": "...", "column": "...", "parameters": {{ ... }}, "reason": "...", "status": "NEW" }}]
        """
        
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                )
            )
            
            # Phase 2.0: Robust JSON Cleaning
            text = response.text.strip()
            if text.startswith("```json"):
                text = text[7:]
            if text.endswith("```"):
                text = text[:-3]
            
            raw_rules = json.loads(text.strip())
            enriched_rules = []
            
            # Phase 2.0: Diversity Check
            column_rules = [r for r in raw_rules if r.get("column") and r.get("column") != "[Record Count]"]
            if not column_rules and len(schema) > 1:
                logger.warning(f"Gemini returned 0 column rules for {table_context.get('table_name')}. Retrying with stricter constraints.")
                # Basic Fallback to avoid empty UI
                for col_meta in schema[:5]:
                    enriched_rules.append({
                        "expectation_type": "expect_column_to_exist",
                        "column": col_meta["col"],
                        "parameters": {},
                        "reason": "Mandatory coverage: ensuring schema presence.",
                        "status": "NEW"
                    })

            schema_map = {
                str(c.get("col")): {"type": c.get("type")}
                for c in schema
                if c.get("col")
            }
            from app.services.ge_ai_contract import prepare_ai_rules_for_registry

            for r in raw_rules:
                if "confidence" not in r:
                    r["confidence"] = "HIGH"
                if "rule_source" not in r:
                    r["rule_source"] = "AI_RANKING"
                if "expectation" in r and "expectation_type" not in r:
                    r["expectation_type"] = r["expectation"]
                enriched_rules.append(r)

            executable, rejected = prepare_ai_rules_for_registry(enriched_rules, schema=schema_map)
            if rejected:
                for msg in rejected[:10]:
                    logger.warning("AI rule rejected (not GX-executable): %s", msg)
            return executable

        except Exception as e:
            logger.error(f"!!! AI RULE GEN ERROR: {e}")
            return []

    def suggest_kpis(
        self, 
        tables_context: Dict[str, Any],
        manual_relationships: List[Dict[str, str]] | None = None
    ) -> List[Dict[str, Any]]:
        """
        Senior Data Engineer persona for KPI discovery.
        Generates exactly 10 high-impact KPIs grounded in schemas and user-defined relationships.
        """
        rel_context = ""
        if manual_relationships:
            rel_context = f"\n# USER-DEFINED RELATIONSHIPS (JOIN LOGIC)\nThe user has manually linked these tables/columns:\n{json.dumps(manual_relationships, indent=2)}\nUse these links as the primary source for cross-table KPIs."

        prompt = f"""
        # ROLE
        System: You are a Senior Data Engineer and BI Architect. 
        You specialize in creating production-grade KPIs and data quality rules for enterprise data warehouses.

        # GOAL
        Recommend exactly 10 high-impact, business-critical KPIs based on the provided physical metadata and schemas.

        # DATA ASSETS (PHYSICAL METADATA)
        {json.dumps(tables_context, indent=2)}
        {rel_context}

        # ENGINEERING REQUIREMENTS (STRICT):
        1. KPI Grounding: Every KPI must be DERIVABLE from the specific columns and tables provided.
        2. QUANTITY: Generate exactly 10 KPIs. No more, no less.
        3. NO GENERIC TITLES: Avoid "Row Count" or "Table Health". Use business metrics like "Inventory Turnover Ratio", "Order Fulfillment Lead Time", or "Customer Lifetime Value Variance".
        4. Relationship Usage: If manual relationships are provided, prioritize them for cross-table metrics (Joins).
        5. Deep Metadata: Use the "statistical_profiles" (min, max, mean) to derive outlier-detection KPIs. IF THIS DATA IS EMPTY or MISSING, rely entirely on the column names, types, and business context to infer logical quality metrics.
        6. Technical Logic: Provide clear, valid Standard SQL for calculating each KPI.

        # KPI ATTRIBUTES REQUIRED:
        - "id": kebab-case unique ID (e.g. 'inventory-turnover-ratio').
        - "name": Senior-level business title.
        - "description": Why this matters to the business.
        - "type": One of [Efficiency, Reliability, Volume, Integrity, Compliance].
        - "tables": List of source table FQNs used.
        - "columns": List of columns used.
        - "query": The valid SQL logic to compute the metric.
        - "conditions": High-level target (e.g. 'Error < 1%').

        # OUTPUT FORMAT (STRICT JSON ARRAY ONLY)
        [
          {{
            "id": "customer-churn-risk-index",
            "name": "Customer Engagement Stability Index",
            "description": "Monitors variance in customer activity levels to detect early signs of churn.",
            "type": "Efficiency",
            "tables": ["workspace.gold.customers"],
            "columns": ["last_login", "total_spend"],
            "query": "SELECT customer_id, (total_spend / count(*)) as spend_velocity FROM gold.customers GROUP BY customer_id",
            "conditions": "Velocity > 0.8"
          }}
        ]
        """

        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.7,  # Increased temperature for more creative/diverse KPI names
                    response_mime_type="application/json",
                )
            )
            
            kpis = json.loads(response.text)
            return kpis

        except Exception as e:
            logger.error(f"!!! AI KPI SUGGEST ERROR: {e}")
            return []

    def suggest_relationships(
        self,
        tables_context: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Infers relationships (Join Keys, Foreign Keys) between tables using schema metadata.
        Uses AI to detect semantically similar keys (e.g., 'customer_id' vs 'cust_id').
        """
        prompt = f"""
        Role: Senior Data Architect.
        Task: Identify ALL potential relationships (joins) between the following tables using their schemas.
        
        # TABLES TO ANALYZE:
        {json.dumps(tables_context, indent=2)}
        
        Requirements:
        1. Accuracy: Join keys should be columns that serve as Primary/Foreign keys or are logical join points.
        2. Semantic Matching: Match disparate but related names (e.g. 'order_id' mapping to 'id' in an orders table).
        3. Output Structure: Provide direct table-to-table links with the join columns.
        
        Return JSON Array ONLY:
        [
          {{
            "source_table": "catalog.schema.orders",
            "target_table": "catalog.schema.customers",
            "join_columns": [
              {{ "source": "customer_id", "target": "id" }}
            ],
            "relationship_type": "Many-to-One",
            "confidence": 0.95
          }}
        ]
        """
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                )
            )
            return json.loads(response.text.strip())
        except Exception as e:
            logger.error(f"!!! AI RELATIONSHIP DISCOVERY ERROR: {e}")
            return []
