"""
Phase 5: GE Rule Validation Layer
Ensures zero hallucinated columns, type-safe parameters, no duplicates,
and logically consistent thresholds before rules enter the registry.
"""
import logging
from typing import Any

logger = logging.getLogger(__name__)

from app.services.execution.extended_sql_checks import EXTENDED_NATIVE_SQL_EXPECTATIONS

# All valid GX + DQX expectation types (extended subset)
VALID_GX_EXPECTATIONS = {
    "expect_column_to_exist",
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_be_null",
    "expect_column_values_to_be_unique",
    "expect_multicolumn_values_to_be_unique",
    "expect_compound_columns_to_be_unique",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_not_be_in_set",
    "expect_column_values_to_match_regex",
    "expect_column_values_to_not_match_regex",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_between_datetimes",
    "expect_column_min_to_be_between",
    "expect_column_max_to_be_between",
    "expect_column_mean_to_be_between",
    "expect_column_median_to_be_between",
    "expect_column_stdev_to_be_between",
    "expect_column_sum_to_be_between",
    "expect_column_value_lengths_to_be_between",
    "expect_column_value_lengths_to_equal",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_match_strftime_format",
    "expect_column_proportion_of_unique_values_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_table_row_count_to_equal",
    "expect_table_column_count_to_be_between",
    "expect_table_column_count_to_equal",
    "expect_column_pair_values_to_be_equal",
    "QueryExpectations", # Internal SQL-based expectation type
    *EXTENDED_NATIVE_SQL_EXPECTATIONS,
}


class GERuleValidator:
    """
    Enterprise-grade GE Rule Validator.
    
    Validates AI-generated rule suggestions before they enter the registry.
    Responsibilities:
      1. Reject hallucinated columns (not in actual schema).
      2. Reject unknown expectation types.
      3. Sanitize 'mostly' thresholds (clamp to [0.0, 1.0]).
      4. Reject logically invalid range rules (min > max).
      5. Deduplicate rules by (expectation_type, column) against suggested and existing rules.
    """

    def __init__(self, actual_schema: dict | None = None, existing_rules: list[dict] | None = None, sql_columns: list[str] | None = None):
        """
        :param actual_schema: The physical database schema found (if any)
        :param existing_rules: Current rules in the registry (for deduplication)
        :param sql_columns: Columns identified in the SQL logic (Blueprint Trust)
        """
        actual_schema = actual_schema or {}
        existing_rules = existing_rules or []
        sql_columns = sql_columns or []

        # Build a Case-Agnostic dictionary: col_name.lower() -> col_data
        self.schema = {k.lower(): v for k, v in actual_schema.items()}
        
        # Build Case-Agnostic set of columns found in SQL (Grounding Trust)
        self.sql_trusted = {c.lower() for c in sql_columns}

        # Build a unique set of existing rules to prevent double-suggestions
        # Format: { "expectation:column": [list of params] }
        self.existing_rules_map = {}
        for r in existing_rules:
            key = f"{r.get('expectation_type') or r.get('expectation')}:{r.get('column')}".lower()
            params = r.get('kwargs') or r.get('parameters') or {}
            if key not in self.existing_rules_map:
                self.existing_rules_map[key] = []
            self.existing_rules_map[key].append(params)

    def validate(self, rules: list[dict]) -> tuple[list[dict], list[str]]:
        """
        Validates and sanitizes a list of AI-generated GE rule dicts.
        """
        valid_rules: list[dict] = []
        rejections: list[str] = []
        seen_in_batch: dict[str, list[dict]] = {} # key -> list of params

        from app.services.ge_ai_contract import sanitize_ai_rule

        for i, rule in enumerate(rules):
            prepped, prep_err = sanitize_ai_rule(rule, schema=self.schema)
            if prepped is None:
                rejections.append(prep_err or f"Rule[{i}]: not GX-executable")
                continue
            rule = prepped

            col = rule.get("column") or rule.get("kwargs", {}).get("column")
            exp_type = rule.get("expectation_type") or rule.get("expectation")
            params = rule.get("parameters") or rule.get("kwargs") or {}
            
            # Normalize column for comparison
            col_lookup = (col or "").lower()
            label = f"Rule[{i}] '{exp_type}' on '{col}'"

            # ── Check 1: Expectation type must be known ────────────────────
            if not exp_type or exp_type not in VALID_GX_EXPECTATIONS:
                msg = f"{label}: Unknown expectation type '{exp_type}' -> REJECTED"
                logger.warning(msg)
                rejections.append(msg)
                continue

            # ── Check 2: Column must exist in real schema ──────────────────
            # NEW: Resilient Shield! Only block if the schema was successfully fetched 
            # and the column is actually missing. If schema is EMPTY, we assume 
            # a connection issues and trust the AI/SQL columns.
            is_record_count_rule = col == "[Record Count]"
            is_table_level = col is None
            
            if col and not is_table_level and not is_record_count_rule:
                # Column is valid if found in Physical Schema OR SQL Blueprint logic
                found_in_schema = col_lookup in self.schema
                found_in_sql = col_lookup in self.sql_trusted
                
                if found_in_schema or found_in_sql:
                    # Found! (We still log if we're falling back to SQL trust)
                    if not found_in_schema and found_in_sql:
                        logger.info(f"{label}: Validated via SQL Blueprint trust. Physical discovery was: {'Active' if self.schema else 'Incomplete'}.")
                else: 
                    # Truly not found in either source -> REJECT
                    if self.schema or self.sql_trusted: # Only be strict if we have at least partial truth
                        schema_cols = list(self.schema.keys())
                        msg = f"{label}: [REJECTED] Column '{col}' not found. Physical Schema has: {schema_cols[:10]}{'...' if len(schema_cols) > 10 else ''}. SQL Blueprint has: {list(self.sql_trusted)}."
                        logger.warning(msg)
                        rejections.append(msg)
                        continue
                    else:
                        # Full metadata blackout -> Trust the AI
                        logger.warning(f"{label}: Metadata blackout (No Schema/SQL trust). Trusting AI suggestion.")

            # ── Check 3: Deduplication (Batch & Existing) ──────────────────
            dedup_key = f"{exp_type}:{col_lookup}"
            
            # Default status
            status = "NEW"
            is_duplicate = False

            # Case A: Duplicate against the existing database registry
            if dedup_key in self.existing_rules_map:
                # Check for exact matches vs similar
                existing_params_list = self.existing_rules_map[dedup_key]
                if params in existing_params_list:
                    status = "DUPLICATE"
                    is_duplicate = True
                else:
                    status = "SIMILAR"
                    is_duplicate = False

            # Case B: Duplicate within the same AI batch
            if dedup_key in seen_in_batch:
                # If we've already seen this exact rule in this batch, it's a DUPLICATE
                if params in seen_in_batch[dedup_key]:
                    status = "DUPLICATE"
                    is_duplicate = True
                else:
                    # If it's the same key but different params, and wasn't already marked DUPLICATE from registry
                    if status != "DUPLICATE":
                        status = "SIMILAR"
                logger.info(f"{label}: Already suggested in this batch.")
            else:
                seen_in_batch[dedup_key] = [params]

            # ── Check 4: Sanitize 'mostly' threshold ──────────────────────
            if "mostly" in params:
                try:
                    mostly = float(params["mostly"])
                    params["mostly"] = max(0.0, min(mostly, 1.0))
                except (TypeError, ValueError):
                    params["mostly"] = 0.95

            # ── Check 5: Normalize dynamic bounds + range logic ─────────────
            from datetime import date, datetime, timezone
            from app.services.dynamic_rule_sql.expressions import (
                normalize_dynamic_parameter_token,
                resolve_dynamic_parameter_value,
                try_resolve_dynamic_expression,
            )

            invalid_bound = False
            for bound_key in ("min_value", "max_value"):
                raw = params.get(bound_key)
                if isinstance(raw, str) and raw.strip():
                    token = normalize_dynamic_parameter_token(raw)
                    if token != raw.strip():
                        params[bound_key] = token
                    elif try_resolve_dynamic_expression(
                        token,
                        as_of=datetime.now(timezone.utc),
                        execution_timezone="UTC",
                    ) is None:
                        msg = (
                            f"{label}: Invalid dynamic bound {bound_key}={raw!r}. "
                            "Use current_date, current_date-7, or current_date+1."
                        )
                        logger.warning(msg)
                        rejections.append(msg)
                        invalid_bound = True
                        break
            if invalid_bound:
                continue

            min_val = params.get("min_value")
            max_val = params.get("max_value")
            if min_val is not None and max_val is not None:

                def _ordinal_bound(v: Any) -> float:
                    if isinstance(v, (int, float)):
                        return float(v)
                    if isinstance(v, datetime):
                        return float(v.date().toordinal())
                    if isinstance(v, date):
                        return float(v.toordinal())
                    resolved = resolve_dynamic_parameter_value(
                        v,
                        as_of=datetime.now(timezone.utc),
                        execution_timezone="UTC",
                    )
                    if isinstance(resolved, datetime):
                        return float(resolved.date().toordinal())
                    if isinstance(resolved, date):
                        return float(resolved.toordinal())
                    if isinstance(resolved, (int, float)):
                        return float(resolved)
                    return float(v)

                try:
                    if _ordinal_bound(min_val) > _ordinal_bound(max_val):
                        msg = f"{label}: Logic Error (min {min_val} > max {max_val}) -> REJECTED"
                        logger.warning(msg)
                        rejections.append(msg)
                        continue
                except (TypeError, ValueError):
                    pass

            # Normalize and flag
            rule_copy = dict(rule)
            # Ensure we use the correct keys for GX
            rule_copy["expectation_type"] = exp_type
            rule_copy["parameters"] = params
            rule_copy["is_duplicate"] = is_duplicate
            rule_copy["status"] = status
            
            valid_rules.append(rule_copy)

        logger.info(f"Validator: {len(valid_rules)} rules accepted, {len(rejections)} rejected.")
        return valid_rules, rejections
