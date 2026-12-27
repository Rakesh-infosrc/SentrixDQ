from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Optional

from app.domain.models import DatasourceType, ExecutionEngine, RuleConfig, TableConfig
from app.core.config import get_settings
from app.core.dependencies import get_current_user, require_admin, require_super_admin
from app.domain.auth_models import User, UserRole
from app.services.platform.store_factory import get_config_store, get_secret_store, get_connections_store
from app.services.rbac_scope_service import RbacScopeService
from app.services.warehouse_column_discovery import column_discovery_error_hint
from app.services.config_store import (
    delete_rule,
    load_table_config,
    parse_config_text,
    replace_rule,
    save_table_config,
    set_rule_lifecycle,
    toggle_rule,
    upsert_rule,
    validate_table_config,
)

logger = logging.getLogger(__name__)


def _parse_databricks_describe_simple_rows(rows: list[Any] | None) -> list[dict[str, Any]]:
    """Parse DESCRIBE TABLE (non-extended) result rows into column metadata."""
    out: list[dict[str, Any]] = []
    for row in rows or []:
        if not row or not row[0]:
            continue
        cn = str(row[0]).strip()
        dt = str(row[1]).strip() if len(row) > 1 else ""
        if cn.startswith("#"):
            continue
        if cn.lower() in ("col_name", "data_type", "comment"):
            continue
        out.append(
            {
                "name": cn,
                "type": (dt or "unknown").lower(),
                "is_partition": False,
                "is_cluster": False,
            }
        )
    return out


def _require_tested_connection(connection_id: str | None, datasource: str | None) -> str | None:
    """
    If connection_id is missing or connection is not tested, return None (caller should return empty).
    Otherwise return the datasource that owns this connection (for filtering).
    """
    if not connection_id:
        return None
    for ds in ("databricks", "snowflake", "bigquery", "aws_athena", "clickhouse", "postgresql"):
        conn = get_connections_store().get_connection(ds, connection_id)
        if conn and conn.get("test_status") == "connected":
            if datasource is None or ds == datasource:
                return ds
    return None


def _normalize_connection_id(connection_id: str | None) -> str | None:
    """Strip whitespace so Firestore doc ids match GET/POST (client typos must not fork configs)."""
    if connection_id is None:
        return None
    s = str(connection_id).strip()
    return s or None


router = APIRouter(prefix="/tables", tags=["rules"])


def _dq_rules_with_editable_metadata(user: User, rules: list[RuleConfig]) -> list[dict[str, Any]]:
    """Serialize rules for read APIs: all rules on an authorized table are visible; ``is_editable`` gates mutations."""
    out: list[dict[str, Any]] = []
    for r in rules:
        d = r.model_dump(mode="json")
        d["is_editable"] = RbacScopeService.dq_rule_mutation_allowed(user, r.created_by)
        out.append(d)
    return out


def _stamp_missing_rule_creators(cfg: TableConfig, username: str | None) -> None:
    """Rules from YAML/JSON upload or legacy imports often omit ``created_by``; attribute to the acting user."""
    if not username or not str(username).strip():
        return
    actor = str(username).strip()
    for rule in cfg.rules or []:
        existing = getattr(rule, "created_by", None)
        if existing is None or not str(existing).strip():
            rule.created_by = actor


class ValidateRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    expectation: str
    column: Optional[str] = None
    columns: Optional[list[str]] = None
    kwargs: dict[str, Any] = Field(default_factory=dict)


class RunRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    expectation: str
    column: Optional[str] = None
    columns: Optional[list[str]] = None
    kwargs: dict[str, Any] = Field(default_factory=dict)
    # Optional: sample data size
    sample_size: int = Field(default=100, ge=10, le=10000)


_SQL_MUTATING_RE = re.compile(
    r"\b(DROP|DELETE|TRUNCATE|INSERT|UPDATE|ALTER|CREATE|MERGE|GRANT|REVOKE|CALL)\b",
    re.IGNORECASE,
)
_REF_TABLE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-`\"]*$")


def _strip_sql_literals_and_comments(sql_text: str) -> str:
    cleaned = re.sub(r"/\*.*?\*/", " ", sql_text, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\n]*", " ", cleaned)
    cleaned = re.sub(r"'(?:''|[^'])*'", "''", cleaned)
    return cleaned


def _validate_rule_semantics(
    expectation: str,
    kwargs: dict[str, Any],
    errors: list[str],
    warnings: list[str],
) -> None:
    """Validate parameter semantics, read-only SQL safety, range bounds, and regex syntax."""
    if "mostly" in kwargs and kwargs["mostly"] is not None:
        try:
            mostly_val = float(kwargs["mostly"])
            if not (0.0 <= mostly_val <= 1.0):
                errors.append("'mostly' must be between 0.0 and 1.0.")
        except (TypeError, ValueError):
            errors.append("'mostly' must be a numeric value between 0.0 and 1.0.")

    min_v = kwargs.get("min_value")
    max_v = kwargs.get("max_value")
    if isinstance(min_v, (int, float)) and isinstance(max_v, (int, float)):
        if float(min_v) > float(max_v):
            errors.append(f"Invalid range bounds: min_value ({min_v}) cannot exceed max_value ({max_v}).")
    if "proportion" in expectation.lower():
        for bound_key in ("min_value", "max_value"):
            val = kwargs.get(bound_key)
            if isinstance(val, (int, float)) and not (0.0 <= float(val) <= 1.0):
                errors.append(f"'{bound_key}' for proportion checks must be between 0.0 and 1.0.")

    regex_pat = kwargs.get("regex")
    if isinstance(regex_pat, str) and regex_pat:
        try:
            re.compile(regex_pat)
        except re.error as exc:
            errors.append(f"Invalid regular expression in 'regex': {exc}")
    regex_list = kwargs.get("regex_list")
    if isinstance(regex_list, list):
        for idx, pat in enumerate(regex_list):
            if isinstance(pat, str):
                try:
                    re.compile(pat)
                except re.error as exc:
                    errors.append(f"Invalid regex at regex_list[{idx}]: {exc}")

    for ref_key in ("reference_table", "ref_table"):
        ref_val = kwargs.get(ref_key)
        if ref_val is not None and str(ref_val).strip():
            if not _REF_TABLE_IDENT_RE.match(str(ref_val).strip()):
                errors.append(f"Invalid {ref_key} identifier: {ref_val!r}")

    if expectation in {"UnexpectedRowsExpectation", "QueryExpectations"}:
        sql_field = "unexpected_rows_query" if expectation == "UnexpectedRowsExpectation" else "sql"
        raw_sql = kwargs.get(sql_field) or kwargs.get("sql") or kwargs.get("unexpected_rows_query")
        if not isinstance(raw_sql, str) or not raw_sql.strip():
            errors.append(f"Custom SQL rule '{expectation}' requires non-empty '{sql_field}'.")
        else:
            stripped = _strip_sql_literals_and_comments(raw_sql).strip()
            semi_parts = [p.strip() for p in stripped.split(";") if p.strip()]
            if len(semi_parts) > 1:
                errors.append("Custom SQL rules must contain a single read-only SQL statement.")
            if _SQL_MUTATING_RE.search(stripped):
                errors.append("Custom SQL rules must be read-only (DDL/DML keywords are not allowed).")
            if raw_sql.count("{{") != raw_sql.count("}}"):
                errors.append("Unbalanced dynamic parameter placeholders ('{{...}}') in SQL.")


@router.post("/validate-rule")
def validate_rule(body: ValidateRuleRequest, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    """
    Validate a rule configuration against Great Expectations and SentrixDQ native rules.
    
    This checks:
    - The expectation exists in Great Expectations or SentrixDQ native/extended registries
    - Required parameters are present
    - Parameter semantics, read-only SQL safety, range bounds, and regex syntax are valid
    - GE expectation construction succeeds (without executing against data)
    
    Returns validation result with detailed errors if invalid.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    expectation = body.expectation
    kwargs = dict(body.kwargs or {})
    
    # Add column/columns to kwargs if provided
    if body.column is not None:
        kwargs["column"] = body.column
    if body.columns is not None:
        kwargs["columns"] = body.columns
    
    result: dict[str, Any] = {
        "valid": False,
        "expectation": expectation,
        "errors": [],
        "warnings": [],
        "details": {},
    }
    
    # Check if Great Expectations is available
    try:
        import great_expectations as ge  # noqa: F401
    except ImportError as e:
        result["errors"].append(f"Great Expectations is not installed: {e}")
        return result
    
    # 1. Resolve schema from our registry
    from app.services.execution.extended_sql_checks import EXTENDED_NATIVE_SQL_EXPECTATIONS
    from app.services.rule_registry import get_expectation_schema

    rule_schema = get_expectation_schema(expectation)
    
    # Check if expectation exists either in GE or our handcrafted / native extended list
    impl = None
    is_handcrafted = expectation in {
        "UnexpectedRowsExpectation",
        "QueryExpectations",
        "expect_multi_source_query_results_to_match_comparison",
        *EXTENDED_NATIVE_SQL_EXPECTATIONS,
    }
    try:
        from great_expectations.expectations.registry import get_expectation_impl  # type: ignore
        impl = get_expectation_impl(expectation)
    except Exception as e:
        # Handcrafted and native extended SQL rules don't need to be in GE registry for validation
        if not is_handcrafted and not rule_schema.get("ok"):
            result["errors"].append(f"Expectation '{expectation}' not found in Great Expectations: {e}")
            return result

    # Filter out internal GE parameters that users shouldn't provide
    internal_params = {
        "batch_id", "result_format", "include_config", "catch_exceptions",
        "meta", "id", "expectation_type", "kwargs", "mostly",
    }
    
    # Determine required and optional keys
    if rule_schema.get("ok"):
        required_field_names = {f["name"] for f in rule_schema.get("required_fields", []) if isinstance(f, dict)}
        defaults = rule_schema.get("defaults", {}) or {}
        optional_keys = {f["name"] for f in rule_schema.get("optional_fields", []) if isinstance(f, dict)}
        optional_keys.update(internal_params)
        
        # If we have a GE implementation, supplement optional keys with GE's runtime/success keys
        if impl:
            optional_keys.update(getattr(impl, "runtime_keys", []) or [])
            optional_keys.update(getattr(impl, "success_keys", []) or [])
    else:
        # Fallback to GE introspection (requires impl)
        domain_keys = getattr(impl, "domain_keys", [])
        success_keys = getattr(impl, "success_keys", [])
        defaults = getattr(impl, "default_kwarg_values", {}) or {}
        
        user_facing_success_keys = [k for k in success_keys if k not in internal_params]
        required_field_names = {k for k in user_facing_success_keys if k not in defaults}
        optional_keys = set(getattr(impl, "runtime_keys", []) or [])
        optional_keys.update(internal_params)
    
    required_keys = {k for k in required_field_names if k not in internal_params and k not in defaults}
    if expectation in {"UnexpectedRowsExpectation", "QueryExpectations"} and "datasource" in required_keys:
        required_keys.discard("datasource")
        optional_keys.add("datasource")
    
    # Check for required parameters
    missing_required = [k for k in required_keys if k not in kwargs]
    if missing_required:
        result["errors"].append(f"Missing required parameters: {', '.join(missing_required)}")
    
    # Check for unknown parameters (warn but don't fail)
    all_possible_keys = required_keys | optional_keys
    if impl:
        all_possible_keys.update(set(getattr(impl, "domain_keys", []) or []))
        all_possible_keys.update(set(getattr(impl, "success_keys", []) or []))
        all_possible_keys.update(set(getattr(impl, "runtime_keys", []) or []))

    unknown_keys = set(kwargs.keys()) - all_possible_keys
    if unknown_keys:
        result["warnings"].append(f"Unknown parameters (may be ignored): {', '.join(unknown_keys)}")

    _validate_rule_semantics(expectation, kwargs, result["errors"], result["warnings"])

    # Stop here for handcrafted / extended native SQL rules as they don't use standard GE instantiation
    if not impl:
        if not result["errors"]:
            result["valid"] = True
            result["details"] = {
                "handcrafted": True,
                "native_sql_extended": expectation in EXTENDED_NATIVE_SQL_EXPECTATIONS,
                "expectation": expectation,
                "provided_keys": list(kwargs.keys()),
            }
        return result
    
    # Try to validate parameter types by checking if expectation can be instantiated
    # We'll create a minimal test dataset to validate the expectation structure (legacy GE <1.0 PandasDataset if present)
    try:
        import importlib.util

        if importlib.util.find_spec("great_expectations.dataset") is None:
            if not result["errors"]:
                result["valid"] = True
                result["details"] = {
                    "expectation_impl": getattr(impl, "__name__", str(impl)),
                    "required_keys": list(required_keys),
                    "optional_keys": list(optional_keys),
                    "provided_keys": list(kwargs.keys()),
                    "note": "Schema and parameter validation passed (GE v1.x structural mode).",
                    "rule_registry_ok": rule_schema.get("ok", False),
                }
            return result

        # Create a simple test dataset (pandas DataFrame with dummy data)
        import pandas as pd
        from great_expectations.dataset import PandasDataset  # type: ignore
        
        # Create minimal test data based on column requirements
        test_data: dict[str, list] = {}
        if "column" in kwargs and isinstance(kwargs["column"], str):
            test_data[kwargs["column"]] = [1, 2, 3, None, 5]  # Include some variety
        elif "columns" in kwargs and isinstance(kwargs["columns"], list):
            for col in kwargs["columns"][:3]:  # Just a few columns
                if isinstance(col, str):
                    test_data[col] = [1, 2, 3, None, 5]
        else:
            # No column specified, create a generic one
            test_data["test_column"] = [1, 2, 3, None, 5]
        
        test_df = pd.DataFrame(test_data)
        test_dataset = PandasDataset(test_df)
        
        # Try to get the expectation method
        if not hasattr(test_dataset, expectation):
            # If expectation method doesn't exist, it might be a newer GE API
            # Still mark as valid if no parameter errors (structure is OK)
            if not result["errors"]:
                result["valid"] = True
                result["warnings"].append(f"Expectation '{expectation}' method not found on dataset (may use newer GE API)")
                result["details"] = {
                    "expectation_impl": getattr(impl, "__name__", str(impl)),
                    "required_keys": list(required_keys),
                    "optional_keys": list(optional_keys),
                    "provided_keys": list(kwargs.keys()),
                    "rule_registry_ok": rule_schema.get("ok", False),
                }
            return result
        
        # Try to call the expectation with the kwargs to validate structure
        # We'll actually call it on test data to ensure it works
        try:
            expectation_method = getattr(test_dataset, expectation)
            
            # Actually call the expectation on test data to validate
            # This will catch parameter errors, type errors, etc.
            ge_result = expectation_method(**kwargs)
            
            # If we got here, the expectation call succeeded
            # Check if result is valid GE format
            if isinstance(ge_result, dict):
                result["valid"] = len(result["errors"]) == 0
                result["details"] = {
                    "expectation_impl": getattr(impl, "__name__", str(impl)),
                    "required_keys": list(required_keys),
                    "optional_keys": list(optional_keys),
                    "provided_keys": list(kwargs.keys()),
                    "test_result_success": ge_result.get("success", None),
                    "rule_registry_ok": rule_schema.get("ok", False),
                }
            else:
                result["warnings"].append(f"Expectation returned unexpected result type: {type(ge_result)}")
                result["valid"] = True  # Still valid if it executed
            
        except TypeError as e:
            # Parameter validation error (wrong types, missing required, etc.)
            error_msg = str(e)
            if "required" in error_msg.lower() or "missing" in error_msg.lower():
                result["errors"].append(f"Parameter validation failed: {error_msg}")
            else:
                result["errors"].append(f"Parameter type error: {error_msg}")
        except ValueError as e:
            # Value validation error
            result["errors"].append(f"Parameter value error: {e}")
        except Exception as e:
            # Other validation error (might be execution error, but structure is OK)
            error_msg = str(e)
            # If it's a data-related error (not parameter error), it's a warning
            if "data" in error_msg.lower() or "column" in error_msg.lower():
                result["warnings"].append(f"Execution warning (structure is valid): {error_msg}")
                result["valid"] = True
            else:
                result["errors"].append(f"Validation error: {error_msg}")
    
    except Exception as e:
        logger.warning(f"Rule validation error: {e}", exc_info=True)
        error_msg = str(e)
        
        # If it's just a dataset import issue, don't fail validation
        if "dataset" in error_msg.lower() or "PandasDataset" in error_msg or "No module named" in error_msg:
            result["warnings"].append(f"Could not perform full dataset validation: {e}")
            # Still mark as valid if no parameter errors
            if not result["errors"]:
                result["valid"] = True
                result["details"] = {
                    "expectation_impl": getattr(impl, "__name__", str(impl)),
                    "required_keys": list(required_keys),
                    "optional_keys": list(optional_keys),
                    "provided_keys": list(kwargs.keys()),
                    "note": "Dataset validation skipped (GE dataset module not available)",
                    "rule_registry_ok": rule_schema.get("ok", False),
                }
        else:
            result["warnings"].append(f"Could not perform full validation: {e}")
            # If we got here, the expectation exists, so mark as valid if no other errors
            if not result["errors"]:
                result["valid"] = True
                result["details"] = {
                    "expectation_impl": getattr(impl, "__name__", str(impl)),
                    "required_keys": list(required_keys),
                    "optional_keys": list(optional_keys),
                    "provided_keys": list(kwargs.keys()),
                    "rule_registry_ok": rule_schema.get("ok", False),
                }
    
    return result


MANUAL_RULE_TIMEOUT_SEC = 60


def _execute_run_rule(body: RunRuleRequest) -> dict[str, Any]:
    """Core run_rule logic (called with timeout from run_rule endpoint)."""
    import logging
    logger = logging.getLogger(__name__)

    result: dict[str, Any] = {
        "success": False,
        "expectation": body.expectation,
        "result": None,
        "error": None,
        "details": {},
    }
    
    # Check if Great Expectations is available
    try:
        import great_expectations as ge  # noqa: F401
    except ImportError as e:
        result["error"] = f"Great Expectations is not installed: {e}"
        return result
    
    # Get the expectation implementation
    try:
        from great_expectations.expectations.registry import get_expectation_impl
        impl = get_expectation_impl(body.expectation)
    except Exception as e:
        result["error"] = f"Could not find expectation '{body.expectation}': {e}"
        return result
    
    # Prepare kwargs
    kwargs = dict(body.kwargs or {})
    if body.column:
        kwargs["column"] = body.column
    if body.columns:
        kwargs["columns"] = body.columns
    
    # Pre-validate required parameters using rule registry
    from app.services.rule_registry import get_expectation_schema
    rule_schema = get_expectation_schema(body.expectation)
    
    if rule_schema and "error" not in rule_schema:
        required_fields = rule_schema.get("required_fields", [])
        missing_params = []
        param_hints = []
        
        for field_info in required_fields:
            field_name = field_info.get("name") if isinstance(field_info, dict) else str(field_info)
            if field_name and field_name not in kwargs:
                missing_params.append(field_name)
                # Add helpful hint about the field
                if isinstance(field_info, dict):
                    field_type = field_info.get("ui_type", field_info.get("type", "unknown"))
                    field_label = field_info.get("label") or field_name
                    param_hints.append(f"  - {field_name} ({field_type}): {field_label}")
                else:
                    param_hints.append(f"  - {field_name}")
        
        if missing_params:
            result["error"] = f"Missing required parameters: {', '.join(missing_params)}"
            result["details"] = {
                "missing_parameters": missing_params,
                "provided_parameters": list(kwargs.keys()),
                "hints": param_hints,
                "expectation": body.expectation,
            }
            return result
    
    # Create test data based on column requirements
    try:
        import pandas as pd
        import numpy as np
        
        # Determine which columns we need
        test_columns = []
        if body.column:
            test_columns.append(body.column)
        elif body.columns:
            test_columns.extend(body.columns[:5])  # Limit to first 5 columns
        else:
            # No column specified, create a generic one
            test_columns = ["test_column"]
        
        # Create sample data with variety
        test_data: dict[str, list] = {}
        for col in test_columns:
            # Create varied data: numbers, strings, nulls, etc.
            data = []
            for i in range(body.sample_size):
                if i % 10 == 0:
                    data.append(None)  # Some nulls
                elif i % 3 == 0:
                    data.append(f"value_{i}")  # Strings
                elif i % 5 == 0:
                    data.append(float(i))  # Floats
                else:
                    data.append(i)  # Integers
            test_data[col] = data
        
        test_df = pd.DataFrame(test_data)
        
        # Try multiple import paths for PandasDataset (GE versions vary)
        dataset = None
        import_error = None
        ge_version = None
        
        # Get GE version first for better error messages
        try:
            import great_expectations as ge
            if hasattr(ge, "__version__"):
                ge_version = ge.__version__
        except Exception:
            pass
        
        # Method 1: GE v1.x+ API (using Validator with Fluent API)
        # For v1.x, we use the fluent API - the simplest approach is read_dataframe()
        # Testing multiple approaches systematically for v1.11.2 compatibility
        if ge_version and ge_version.startswith("1."):
            try:
                from great_expectations import get_context  # type: ignore
                
                # Create an ephemeral context (in-memory, no filesystem)
                context = get_context(mode="ephemeral")
                
                # Approach 0: Simplest - use read_dataframe() which returns a validator directly
                # This is the recommended approach for v1.11.2
                validator = None
                try:
                    logger.debug("Approach 0: Trying read_dataframe() - simplest v1.11.2 approach")
                    datasource_name = "pandas_datasource_test"
                    asset_name = f"test_data_asset_{id(test_df)}"
                    
                    # Use read_dataframe which creates datasource, asset, and returns validator
                    # In v1.11.2, try different method names
                    pandas_source = context.sources.add_pandas(datasource_name)
                    
                    # Try read_dataframe method (if it exists)
                    if hasattr(pandas_source, 'read_dataframe'):
                        validator = pandas_source.read_dataframe(
                            test_df,
                            asset_name=asset_name
                        )
                    elif hasattr(pandas_source, 'read_pandas'):
                        validator = pandas_source.read_pandas(
                            test_df,
                            asset_name=asset_name
                        )
                    else:
                        # If read_dataframe doesn't exist, create asset and use it
                        asset = pandas_source.add_dataframe_asset(name=asset_name)
                        # Try to get batch from asset with dataframe
                        batch = asset.get_batch(dataframe=test_df)
                        validator = context.get_validator(batch_list=[batch])
                    
                    logger.debug("Approach 0 succeeded - using read_dataframe() or equivalent")
                except Exception as e0:
                    logger.debug(f"Approach 0 (read_dataframe) failed: {e0}", exc_info=True)
                    
                    # Fallback: Manual approach with datasource and asset
                    # Add a pandas datasource using the fluent API
                    datasource_name = "pandas_datasource_test"
                    try:
                        # Try to get existing datasource first (using non-deprecated API)
                        datasource = context.data_sources.get(datasource_name)
                    except Exception:
                        # Create new datasource using fluent API
                        datasource = context.data_sources.add_pandas(name=datasource_name)
                    
                    # Create a dataframe asset (without passing dataframe - that comes later)
                    asset_name = f"test_data_asset_{id(test_df)}"  # Unique name to avoid conflicts
                    try:
                        # Try to get existing asset
                        asset = datasource.get_asset(asset_name)
                    except Exception:
                        # Create new dataframe asset
                        asset = datasource.add_dataframe_asset(name=asset_name)
                
                    # Approach 1: Try build_batch_request() with no arguments, then add dataframe
                    # In v1.11.2, build_batch_request might not take dataframe directly
                    if validator is None:
                        try:
                            logger.debug("Approach 1: Trying build_batch_request() with no args")
                            batch_request = asset.build_batch_request()
                            # Then try to add dataframe to the batch request
                            if hasattr(batch_request, 'options'):
                                batch_request.options = {"dataframe": test_df}
                            validator = context.get_validator(batch_request=batch_request)
                            logger.debug("Approach 1 succeeded")
                        except Exception as e1:
                            logger.debug(f"Approach 1 failed: {e1}")
                    
                            # Approach 2: Try using the asset's get_batch method directly
                            if validator is None:
                                try:
                                    logger.debug("Approach 2: Trying asset.get_batch() directly")
                                    # Check if asset has get_batch method
                                    if hasattr(asset, 'get_batch'):
                                        batch = asset.get_batch(dataframe=test_df)
                                        validator = context.get_validator(batch_list=[batch])
                                        logger.debug("Approach 2 succeeded")
                                    else:
                                        raise Exception("Asset has no get_batch method")
                                except Exception as e2:
                                    logger.debug(f"Approach 2 failed: {e2}")
                        
                        # Approach 3: Try using datasource's add_dataframe_asset with dataframe at creation
                        try:
                            logger.debug("Approach 3: Trying add_dataframe_asset with dataframe")
                            # Delete old asset and create new one with dataframe
                            try:
                                datasource.delete_asset(asset_name)
                            except Exception:
                                pass
                            # Try creating asset with dataframe parameter
                            asset_with_df = datasource.add_dataframe_asset(name=asset_name, dataframe=test_df)
                            batch_request = asset_with_df.build_batch_request()
                            validator = context.get_validator(batch_request=batch_request)
                            logger.debug("Approach 3 succeeded")
                        except Exception as e3:
                            logger.debug(f"Approach 3 failed: {e3}")
                            
                            # Approach 4: Use RuntimeBatchRequest with proper structure
                            try:
                                logger.debug("Approach 4: Trying RuntimeBatchRequest")
                                from great_expectations.core.batch import RuntimeBatchRequest  # type: ignore
                                # Create RuntimeBatchRequest with proper structure for v1.11
                                batch_request = RuntimeBatchRequest(
                                    datasource_name=datasource_name,
                                    data_connector_name="default_runtime_data_connector",
                                    data_asset_name=asset_name,
                                    runtime_parameters={"batch_data": test_df},
                                    batch_identifiers={"default_identifier_name": "test"}
                                )
                                # Get batches first, then create validator
                                batches = context.get_batch_list_from_batch_request(batch_request=batch_request)
                                if batches:
                                    validator = context.get_validator(batch_list=batches)
                                    logger.debug("Approach 4 succeeded")
                                else:
                                    raise Exception("No batches returned from RuntimeBatchRequest")
                            except Exception as e4:
                                logger.debug(f"Approach 4 failed: {e4}")
                                
                                # Approach 5: Use context's add_or_update_expectation_suite and get_validator with direct batch
                                try:
                                    logger.debug("Approach 5: Trying context.get_validator with direct batch creation")
                                    # Try to get batches using the datasource's execution engine
                                    batches = context.get_batch_list_from_batch_request(
                                        batch_request={
                                            "datasource_name": datasource_name,
                                            "data_asset_name": asset_name,
                                            "runtime_parameters": {"batch_data": test_df}
                                        }
                                    )
                                    if batches and len(batches) > 0:
                                        validator = context.get_validator(batch_list=batches)
                                        logger.debug("Approach 5 succeeded")
                                    else:
                                        raise Exception("No batches returned")
                                except Exception as e5:
                                    logger.debug(f"Approach 5 failed: {e5}")
                                    
                                    # Approach 6: Simplest possible - use context's add_batch and get_validator
                                    try:
                                        logger.debug("Approach 6: Trying simplest batch creation")
                                        # Create a batch request dict manually
                                        batch_request_dict = {
                                            "datasource_name": datasource_name,
                                            "data_asset_name": asset_name,
                                        }
                                        
                                        # Try to add the dataframe as runtime data
                                        # In v1.11, we might need to use the datasource's add_batch method
                                        if hasattr(datasource, 'add_batch'):
                                            batch = datasource.add_batch(dataframe=test_df, name="test_batch")
                                            validator = context.get_validator(batch_list=[batch])
                                            logger.debug("Approach 6 succeeded")
                                        else:
                                            # Last resort: try to create validator using the execution engine directly
                                            from great_expectations.execution_engine import PandasExecutionEngine  # type: ignore
                                            execution_engine = PandasExecutionEngine()
                                            
                                            # Try to use the validator's from_dataframe method if it exists
                                            from great_expectations.validator.validator import Validator  # type: ignore
                                            if hasattr(Validator, 'from_dataframe'):
                                                validator = Validator.from_dataframe(dataframe=test_df)
                                                logger.debug("Approach 6 succeeded (from_dataframe)")
                                            else:
                                                # Create validator with execution engine and data
                                                # In v1.11, we need to create a proper batch first
                                                from great_expectations.core.batch import Batch  # type: ignore
                                                # Create a minimal batch with the dataframe
                                                batch = Batch(data=test_df)
                                                validator = Validator(
                                                    execution_engine=execution_engine,
                                                    batches=[batch]
                                                )
                                                logger.debug("Approach 6 succeeded (direct execution engine with Batch)")
                                    except Exception as e6:
                                        logger.debug(f"Approach 6 failed: {e6}")
                                        raise Exception(f"All approaches failed. Last error: {e6}")
                
                    # Continue with other approaches if Approach 0 failed
                    # (Approach 1-6 code continues here)
                    
                if validator is None:
                    raise Exception("Could not create validator using any approach")
                
                dataset = validator
                logger.debug(f"Using GE v1.x Validator API (version {ge_version})")
                
            except Exception as e1:
                import_error = f"v1.x Validator API failed: {str(e1)}"
                logger.debug(f"GE v1.x Validator approach failed: {e1}", exc_info=True)
        
        # Method 2: Legacy PandasDataset API (v0.x)
        if dataset is None:
            try:
                from great_expectations.core import PandasDataset  # type: ignore
                dataset = PandasDataset(test_df)
                logger.debug("Using great_expectations.core.PandasDataset")
            except ImportError as e2:
                import_error = str(e2) if not import_error else f"{import_error}; core.PandasDataset: {str(e2)}"
                # Method 3: Legacy API (v0.15-0.17)
                try:
                    from great_expectations.dataset import PandasDataset  # type: ignore
                    dataset = PandasDataset(test_df)
                    logger.debug("Using great_expectations.dataset.PandasDataset")
                except ImportError as e3:
                    import_error = f"{import_error}; dataset.PandasDataset: {str(e3)}"
                    # Method 4: Alternative import path (some versions)
                    try:
                        import great_expectations as ge
                        if hasattr(ge, "from_pandas"):
                            dataset = ge.from_pandas(test_df)
                            logger.debug("Using ge.from_pandas()")
                        elif hasattr(ge, "PandasDataset"):
                            dataset = ge.PandasDataset(test_df)
                            logger.debug("Using ge.PandasDataset")
                    except Exception as e4:
                        import_error = f"{import_error}; ge.from_pandas/PandasDataset: {str(e4)}"
        
        if dataset is None:
            result["error"] = f"Could not create Great Expectations dataset/validator. The installed GE version ({ge_version or 'unknown'}) may not be compatible with the expected API."
            result["details"] = {
                "hint": f"For GE v1.x, ensure all dependencies are installed. For v0.x, try: pip install 'great_expectations>=0.15.0'",
                "import_error": import_error,
                "test_data_shape": test_df.shape,
                "test_columns": list(test_df.columns),
                "ge_version": ge_version,
            }
            return result
        
        # Get the expectation method
        # For v1.x Validator, expectations are accessed via validator.expect_* methods
        # For v0.x PandasDataset, they're also accessed the same way
        expectation_method = None
        if hasattr(dataset, body.expectation):
            expectation_method = getattr(dataset, body.expectation)
        elif hasattr(dataset, "expect_column_values_to_not_be_null"):  # Test if it's a validator
            # Try to get the method dynamically
            try:
                expectation_method = getattr(dataset, body.expectation)
            except AttributeError:
                pass
        
        if expectation_method is None:
            result["error"] = f"Expectation '{body.expectation}' is not available. Available methods: {[m for m in dir(dataset) if m.startswith('expect_')][:5]}..."
            return result
        
        # Execute the expectation
        try:
            ge_result = expectation_method(**kwargs)
            
            # Handle both dict and ExpectationValidationResult objects
            if isinstance(ge_result, dict):
                result_dict = ge_result
            else:
                # Try to convert ExpectationValidationResult to dict
                try:
                    # ExpectationValidationResult has to_json_dict() or to_dict() method
                    if hasattr(ge_result, 'to_json_dict'):
                        result_dict = ge_result.to_json_dict()
                    elif hasattr(ge_result, 'to_dict'):
                        result_dict = ge_result.to_dict()
                    elif hasattr(ge_result, '__dict__'):
                        # Fallback: use __dict__ if available
                        result_dict = ge_result.__dict__
                    else:
                        # Last resort: convert to string representation
                        result_dict = {"raw_result": str(ge_result), "type": str(type(ge_result))}
                except Exception as e_convert:
                    logger.debug(f"Failed to convert result to dict: {e_convert}")
                    result_dict = {"raw_result": str(ge_result), "type": str(type(ge_result)), "conversion_error": str(e_convert)}
            
            # Extract success and details from result_dict
            result["success"] = True
            result["result"] = result_dict
            
            # Extract success status and counts
            success = result_dict.get("success", False)
            result_data = result_dict.get("result", {})
            
            # If result_data is empty or not a dict, use result_dict itself
            if not isinstance(result_data, dict) or not result_data:
                result_data = result_dict
            
            # Extract counts and other details
            unexpected_count = None
            element_count = None
            observed_value = None
            
            if isinstance(result_data, dict):
                unexpected_count = result_data.get("unexpected_count")
                element_count = result_data.get("element_count")
                observed_value = result_data.get("observed_value")
            
            result["details"] = {
                "test_data_shape": test_df.shape,
                "test_columns": list(test_df.columns),
                "expectation_success": success,
                "unexpected_count": unexpected_count,
                "element_count": element_count,
                "observed_value": observed_value,
            }
        
        except TypeError as e:
            error_msg = str(e)
            if "required" in error_msg.lower() or "missing" in error_msg.lower():
                result["error"] = f"Missing required parameters: {error_msg}"
            else:
                result["error"] = f"Parameter error: {error_msg}"
            result["details"] = {"provided_kwargs": list(kwargs.keys())}
        
        except Exception as e:
            error_msg = str(e)
            exception_type = type(e).__name__
            
            # Handle Pydantic ValidationError specifically
            if "ValidationError" in exception_type or "validation error" in error_msg.lower():
                # Parse the error message to extract missing field names
                import re
                # Pattern: "field_name\n  field required" or "value_set field required"
                field_match = re.search(r'(\w+)\s+field required', error_msg)
                missing_field = field_match.group(1) if field_match else None
                
                if missing_field:
                    # Get info about this field from rule registry
                    rule_schema = get_expectation_schema(body.expectation)
                    field_hint = ""
                    if rule_schema and "error" not in rule_schema:
                        for field_info in rule_schema.get("required_fields", []):
                            fname = field_info.get("name") if isinstance(field_info, dict) else str(field_info)
                            if fname == missing_field:
                                if isinstance(field_info, dict):
                                    field_type = field_info.get("ui_type", field_info.get("type", "unknown"))
                                    field_label = field_info.get("label") or fname
                                    field_hint = f" ({field_type}: {field_label})"
                                break
                    
                    result["error"] = f"Missing required parameter: '{missing_field}'{field_hint}"
                    result["details"] = {
                        "missing_parameter": missing_field,
                        "provided_parameters": list(kwargs.keys()),
                        "expectation": body.expectation,
                        "hint": f"Add '{missing_field}' to the rule's kwargs before running",
                    }
                else:
                    result["error"] = f"Validation error: {error_msg}"
                    result["details"] = {
                        "exception_type": exception_type,
                        "provided_kwargs": list(kwargs.keys()),
                    }
            else:
                result["error"] = f"Exception during execution: {error_msg}"
                result["details"] = {"exception_type": exception_type}
            
            logger.debug(f"Error executing expectation: {e}", exc_info=True)
    
    except Exception as e:
        result["error"] = f"Error creating test data or executing rule: {str(e)}"
        logger.exception("Error in run_rule")

    return result


@router.post("/run-rule")
def run_rule(body: RunRuleRequest) -> dict[str, Any]:
    """
    Deprecated: rules are run on the real table only (no in-memory/synthetic data).
    Use POST /tables/{datasource}/{table_name}/rules/run with body {"rule_id": "..."} instead.
    """
    raise HTTPException(
        status_code=410,
        detail={
            "message": "This endpoint is deprecated. Run rules on the real table using POST /tables/{datasource}/{table_name}/rules/run with body {\"rule_id\": \"<rule_id>\"}.",
            "replacement": "/tables/{datasource}/{table_name}/rules/run",
        },
    )


@router.get("/{datasource}/{table_name}/columns/debug")
def debug_table_columns(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    admin: User = Depends(require_super_admin),
) -> dict[str, Any]:
    """
    Debug endpoint to check column discovery status for a specific table.
    Requires connection_id to be provided.
    """
    import logging
    from app.services.platform.store_factory import get_secret_store
    
    logger = logging.getLogger(__name__)
    result: dict[str, Any] = {
        "datasource": datasource.value,
        "table_name": table_name,
        "config_exists": False,
        "execution_engine": None,
        "credentials_configured": False,
        "columns": [],
        "errors": [],
    }
    
    # Check if config exists
    env = get_settings().environment.value
    try:
        item = get_config_store().get_table_config(env, datasource.value, table_name)
        if item and isinstance(item.get("config_json"), dict):
            result["config_exists"] = True
            cfg = validate_table_config(item["config_json"])
            result["execution_engine"] = cfg.execution_engine.value
        else:
            result["errors"].append("Table config not found in config store")
    except Exception as e:
        result["errors"].append(f"Failed to load config: {str(e)}")
    
    # Check credentials
    try:
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        result["credentials_configured"] = bool(creds)
        if not creds:
            result["errors"].append(f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first.")
    except Exception as e:
        result["errors"].append(f"Failed to load credentials: {str(e)}")
    
    # Try column discovery
    if result["config_exists"] and result["credentials_configured"]:
        try:
            # Call the actual column endpoint
            from app.api.routes_rules import list_table_columns
            cols_result = list_table_columns(datasource, table_name, connection_id=connection_id)
            result["columns"] = cols_result.get("columns", [])
            if cols_result.get("error"):
                result["errors"].append(f"Column discovery error: {cols_result.get('error')} - {cols_result.get('details', '')}")
        except Exception as e:
            result["errors"].append(f"Column discovery exception: {str(e)}")
            logger.exception("Debug column discovery failed")
    
    return result


@router.get("/{datasource}/debug")
def debug_tables(
    datasource: DatasourceType,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    admin: User = Depends(require_super_admin),
) -> dict[str, Any]:
    """
    Debug endpoint to check table discovery and storage status.
    Requires connection_id to be provided.
    """
    import logging
    from app.services.platform.store_factory import get_secret_store
    
    logger = logging.getLogger(__name__)
    result: dict[str, Any] = {
        "datasource": datasource.value,
        "credentials_configured": False,
        "discovery_status": "not_attempted",
        "config_store_status": "not_checked",
        "discovered_tables": [],
        "stored_tables": [],
    }
    
    # Check credentials
    try:
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        result["credentials_configured"] = bool(creds)
        if not creds:
            result["credentials_error"] = f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."
    except Exception as e:
        result["credentials_error"] = str(e)
    
    # Try discovery
    if result["credentials_configured"]:
        try:
            if datasource == DatasourceType.databricks:
                discovery_result = _discover_databricks_tables(creds, connection_id)
            elif datasource == DatasourceType.snowflake:
                discovery_result = _discover_snowflake_tables(creds, connection_id)
            else:
                discovery_result = {"tables": [], "count": 0}
            
            result["discovery_status"] = "success"
            result["discovered_tables"] = discovery_result.get("tables", [])[:10]  # First 10
            result["discovered_count"] = discovery_result.get("count", 0)
        except Exception as e:
            result["discovery_status"] = "failed"
            result["discovery_error"] = str(e)
            logger.exception("Discovery failed")
    
    # Check Config Store
    env = get_settings().environment.value
    try:
        items = get_config_store().list_tables(env, datasource.value)
        result["config_store_status"] = "success"
        result["stored_tables"] = [{"table_name": t.get("table_name")} for t in stored[:10]]  # First 10
        result["stored_count"] = len(stored)
    except Exception as e:
        result["config_store_status"] = "failed"
        result["store_error"] = str(e)
        logger.exception("Config store query failed")
    
    return result


class UploadConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datasource: DatasourceType
    table_name: str
    config_text: str
    format: Literal["yaml", "json"]
    merge: bool = False  # If True, append rules to existing config and skip duplicates by rule_id


class RuleOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_index: int = Field(..., ge=0)
    severity: str | None = None
    weight: float | None = None
    rule_name: str | None = None


class DuplicateResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_name: str
    action: Literal["skip", "overwrite", "import_new"]


class ConfigImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datasource: DatasourceType
    table_name: str
    config_text: str
    format: Literal["yaml", "json"]
    connection_id: str | None = None
    table_columns: list[str] | None = None
    merge: bool = True
    rules_overrides: list[RuleOverride] = Field(default_factory=list)
    resolutions: list[DuplicateResolution] = Field(default_factory=list)


def _assert_table_import_access(
    user: User,
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None,
) -> str | None:
    cid = _normalize_connection_id(connection_id)
    if RbacScopeService.is_super_admin(user):
        return cid
    from app.services.platform.store_factory import get_connections_store

    connection_name = None
    if cid:
        conn = get_connections_store().get_connection(datasource.value, cid)
        connection_name = conn.get("connection_name") if conn else None
    if not RbacScopeService.table_allowed(user, datasource.value, cid, connection_name, table_name):
        raise HTTPException(
            status_code=403,
            detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account.",
        )
    return cid


def _load_existing_cfg_for_import(
    env: str,
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None,
) -> TableConfig | None:
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    if not item or not isinstance(item.get("config_json"), dict):
        return None
    try:
        return validate_table_config(item["config_json"])
    except ValueError:
        return None


@router.post("/config/import/preview")
def preview_config_import_endpoint(
    body: ConfigImportRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    cid = _assert_table_import_access(current_user, body.datasource, body.table_name, body.connection_id)
    env = get_settings().environment.value
    existing_cfg = _load_existing_cfg_for_import(env, body.datasource, body.table_name, cid)

    from app.services.rule_config_import_service import preview_config_import

    return preview_config_import(
        body.config_text,
        body.format,
        datasource=body.datasource.value,
        table_name=body.table_name,
        connection_id=cid,
        rules_overrides=[o.model_dump(mode="json") for o in body.rules_overrides],
        existing_cfg=existing_cfg,
        table_columns=body.table_columns,
    )


@router.post("/config/import")
def commit_config_import_endpoint(
    body: ConfigImportRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.audit_service import audit_service
    from app.services.rule_config_import_service import commit_config_import

    cid = _assert_table_import_access(current_user, body.datasource, body.table_name, body.connection_id)
    env = get_settings().environment.value
    existing_cfg = _load_existing_cfg_for_import(env, body.datasource, body.table_name, cid)

    cfg, errors, stats = commit_config_import(
        body.config_text,
        body.format,
        datasource=body.datasource.value,
        table_name=body.table_name,
        connection_id=cid,
        rules_overrides=[o.model_dump(mode="json") for o in body.rules_overrides],
        resolutions=[r.model_dump(mode="json") for r in body.resolutions],
        merge=body.merge,
        existing_cfg=existing_cfg,
        username=current_user.username,
        table_columns=body.table_columns,
    )
    if errors:
        raise HTTPException(status_code=422, detail={"message": "Import validation failed.", "errors": errors})

    assert cfg is not None
    audit_service.log_config_change(
        user=current_user,
        action="IMPORT_CONFIG",
        resource_type="TABLE_CONFIG",
        resource_id=body.table_name,
        details={"datasource": body.datasource.value, **stats},
    )

    try:
        stored_item = get_config_store().upsert_table_config(
            env, body.datasource.value, body.table_name, cfg.model_dump(mode="json")
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store config.", "error": str(e)})

    return {
        "status": "success",
        "message": f"Imported {stats.get('imported', 0)} rule(s).",
        "stats": stats,
        "version": stored_item.get("version") if isinstance(stored_item, dict) else None,
        "updated_at": stored_item.get("updated_at") if isinstance(stored_item, dict) else None,
    }


class ToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class LifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lifecycle_status: Literal["DRAFT", "ACTIVE", "DISABLED", "DEPRECATED"]


def _clean_schema_error(detail: str) -> dict[str, Any]:
    """
    Our validator raises ValueError with a JSON string for clean UI display.
    If it's not JSON, wrap as message.
    """

    try:
        parsed = json.loads(detail)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {"message": detail}


@router.get("/{datasource}/list")
def list_tables(
    datasource: DatasourceType,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """
    List tables that have a stored config for a datasource.
    Filters by user access scope.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    from app.services.catalog.connection_scope_filter import (
        _catalogs_from_connection_scope,
        filter_discovered_tables_by_connection_scope,
        is_table_in_connection_scope,
        table_fqn_from_row,
    )

    env = get_settings().environment.value
    try:
        items = get_config_store().list_tables(env, datasource.value)
        from app.services.platform.store_factory import get_connections_store

        all_conns = get_connections_store().list_connections(datasource.value)
        conn_by_id = {c["id"]: c for c in all_conns if "id" in c}
        conn_map = {cid: c.get("connection_name") for cid, c in conn_by_id.items()}

        filtered = []
        for item in items:
            t_name = item.get("table_name", "")
            config_json = item.get("config_json")
            cid = config_json.get("connection_id") if isinstance(config_json, dict) else None
            conn_name = conn_map.get(cid) if cid else None
            conn_doc = conn_by_id.get(cid) if cid else None
            if conn_doc and not is_table_in_connection_scope(t_name, conn_doc):
                continue
            if not RbacScopeService.is_super_admin(current_user) and not RbacScopeService.table_allowed(
                current_user, datasource.value, cid, conn_name, t_name
            ):
                continue
            filtered.append(item)
        items = filtered
        logger.info(f"Listed {len(items)} tables (filtered) from store for {datasource.value}")
    except Exception as e:
        logger.error(f"Failed to list configured tables for {datasource.value}: {e}", exc_info=True)
        items = []

    if datasource == DatasourceType.databricks and not items:
        try:
            from app.services.platform.store_factory import get_connections_store, get_secret_store

            live_items: list[dict[str, Any]] = []
            seen: set[tuple[str, str]] = set()
            for conn in get_connections_store().list_connections(datasource.value):
                connection_id = str(conn.get("id") or "").strip()
                if not connection_id or conn.get("test_status") != "connected" or not conn.get("is_active", False):
                    continue
                conn_name = (conn.get("connection_name") or "").strip() or None
                creds = get_secret_store().load_secret(datasource.value, connection_id)
                if not creds:
                    continue
                discovered: list[dict[str, Any]] = []
                catalogs = _catalogs_from_connection_scope(conn)
                if catalogs:
                    for catalog in catalogs:
                        discovery = _discover_databricks_tables(
                            creds,
                            None,
                            allowed_databases=[catalog],
                        )
                        discovered.extend(discovery.get("tables") or [])
                else:
                    discovery = _discover_databricks_tables(creds, None)
                    discovered = discovery.get("tables") or []
                scoped = filter_discovered_tables_by_connection_scope(discovered, conn)
                for row in scoped:
                    table_name = table_fqn_from_row(row)
                    if not table_name:
                        continue
                    if not RbacScopeService.is_super_admin(current_user) and not RbacScopeService.table_allowed(
                        current_user, datasource.value, connection_id, conn_name, table_name
                    ):
                        continue
                    key = (connection_id, table_name)
                    if key in seen:
                        continue
                    seen.add(key)
                    live_items.append(
                        {
                            "table_name": table_name,
                            "datasource": datasource.value,
                            "config_json": {
                                "table_name": table_name,
                                "datasource": datasource.value,
                                "connection_id": connection_id,
                                "rules": [],
                            },
                            "version": None,
                            "updated_at": None,
                            "updated_by": "live-discovery",
                        }
                    )
            items = sorted(live_items, key=lambda item: item.get("table_name") or "")
            logger.info("Listed %s Databricks tables from live connection fallback", len(items))
        except Exception as e:
            logger.warning("Databricks live list fallback failed: %s", e, exc_info=True)
        
    return {"datasource": datasource.value, "tables": items}


@router.get("/{datasource}/list-summary")
def list_tables_summary(
    datasource: DatasourceType,
    connection_id: str | None = Query(None, description="Filter configs to this connection"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Lightweight table list for Asset Catalog (no config_json / rules payload)."""
    import logging

    logger = logging.getLogger(__name__)
    env = get_settings().environment.value
    try:
        items = get_config_store().list_tables(env, datasource.value)
        if not RbacScopeService.is_super_admin(current_user):
            from app.services.platform.store_factory import get_connections_store

            all_conns = get_connections_store().list_connections(datasource.value)
            conn_map = {c["id"]: c.get("connection_name") for c in all_conns if "id" in c}
            filtered = []
            for item in items:
                t_name = item.get("table_name", "")
                config_json = item.get("config_json")
                cid = config_json.get("connection_id") if isinstance(config_json, dict) else None
                if connection_id and cid and str(cid) != connection_id:
                    continue
                conn_name = conn_map.get(cid) if cid else None
                if RbacScopeService.table_allowed(
                    current_user, datasource.value, cid, conn_name, t_name
                ):
                    filtered.append(
                        {
                            "table_name": t_name,
                            "connection_id": cid,
                            "updated_at": item.get("updated_at"),
                            "version": item.get("version"),
                        }
                    )
            items = filtered
        else:
            slim = []
            for item in items:
                config_json = item.get("config_json")
                cid = config_json.get("connection_id") if isinstance(config_json, dict) else None
                if connection_id and cid and str(cid) != connection_id:
                    continue
                slim.append(
                    {
                        "table_name": item.get("table_name"),
                        "connection_id": cid,
                        "updated_at": item.get("updated_at"),
                        "version": item.get("version"),
                    }
                )
            items = slim
        logger.info("Listed %s table summaries for %s", len(items), datasource.value)
    except Exception as e:
        logger.error("list-summary failed for %s: %s", datasource.value, e, exc_info=True)
        items = []
    return {"datasource": datasource.value, "tables": items}


@router.get("/{datasource}/list-with-rules")
def list_tables_with_rules(
    datasource: DatasourceType,
    limit: int = Query(200, ge=1, le=500),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """
    List tables that have at least one ACTIVE rule configured.
    Filters by user access scope.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    env = get_settings().environment.value
    try:
        items = get_config_store().list_tables_with_rules(env, datasource.value, limit=limit)
        
        from app.services.platform.store_factory import get_connections_store

        all_conns = get_connections_store().list_connections(datasource.value)
        conn_map = {c["id"]: c.get("connection_name") for c in all_conns if "id" in c}

        filtered = []
        for item in items:
            t_name = item.get("table_name", "")
            config_json = item.get("config_json")
            cid = config_json.get("connection_id") if isinstance(config_json, dict) else None
            conn_name = conn_map.get(cid) if cid else None
            if RbacScopeService.is_super_admin(current_user) or RbacScopeService.table_allowed(
                current_user, datasource.value, cid, conn_name, t_name
            ):
                filtered.append(item)

        items = filtered
        logger.info(f"Listed {len(items)} tables (filtered) with rules for {datasource.value}")
    except Exception as e:
        logger.error(f"Failed to list tables with rules for {datasource.value}: {e}", exc_info=True)
        items = []
    return {"datasource": datasource.value, "tables": items}


def _get_creds_for_discovery(datasource: str, connection_id: str | None):
    """
    Get credentials for table discovery/sync. Uses only integration connections.
    Returns (creds dict or None, connection_meta or None, error_message or None).
    """
    from app.services.platform.store_factory import get_secret_store

    if not connection_id:
        return None, None, "No connection selected. Configure and test a connection in the Integrations tab first."
    conn = get_connections_store().get_connection(datasource, connection_id)
    if not conn:
        return None, None, "Connection not found."
    if conn.get("test_status") != "connected":
        return None, None, "Connection has not been tested successfully. Test the connection in the Integrations tab first."
    creds = get_secret_store().load_secret(datasource, connection_id)
    if not creds:
        if datasource == "bigquery":
            # BigQuery can use ADC if no explicit secret/JSON is saved
            return {}, conn, None
        return None, None, "No credentials saved locally. Please re-save this connection in the Integrations tab to populate the local secrets store."
    return creds, conn, None


def _resolve_connection_id_dynamically(datasource: DatasourceType, table_name: str, connection_id: str | None = None) -> str | None:
    """
    Dynamically resolve the connection_id for a table.
    1. Use provided connection_id if exists.
    2. Try to get it from TableConfig.
    3. Deep Probe: Test all available 'connected' integrations to see which one has the table.
    4. Self-Heal: Update TableConfig if found.
    """
    from app.core.config import get_settings
    from app.services.platform.store_factory import get_config_store, get_connections_store, get_secret_store
    
    env = get_settings().environment.value
    
    # 1. Use provided
    if connection_id:
        return connection_id
        
    # 2. Try TableConfig
    try:
        item = get_config_store().get_table_config(env, datasource.value, table_name)
        if item and "config_json" in item:
            connection_id = item["config_json"].get("connection_id")
            if connection_id:
                return connection_id
    except Exception as e:
        logger.debug(f"Config lookup failed for {table_name}: {e}")

    # 3. Deep Probe
    if datasource not in [DatasourceType.databricks, DatasourceType.snowflake, DatasourceType.bigquery]:
        # Fallback to legacy behavior for other datasources for now
        try:
            conns = get_connections_store().list_connections(datasource.value)
            active = [c for c in conns if c.get("test_status") == "connected"]
            return active[0]["id"] if active else (conns[0]["id"] if conns else None)
        except:
            return None

    # For Databricks, Snowflake, and BigQuery, we probe all active connections for efficiency
    try:
        conns = get_connections_store().list_connections(datasource.value)
        active_conns = [c for c in conns if c.get("test_status") == "connected"]
        if not active_conns:
            # Fallback to any connection if none mark 'connected'
            return conns[0]["id"] if conns else None
        
        # If no table name provided, just use the first active connection
        if not table_name:
            return active_conns[0]["id"]

        # Check if table exists in any of the active connections
        for conn_meta in active_conns:
            cid = conn_meta["id"]
            creds = get_secret_store().load_secret(datasource.value, cid)
            if not creds:
                # For BigQuery, creds might be empty if using ADC
                if datasource != DatasourceType.bigquery:
                    continue
                creds = {}
            
            try:
                if datasource == DatasourceType.databricks:
                    res = _discover_databricks_tables(creds, None)
                elif datasource == DatasourceType.snowflake:
                    # Parse database name from table_name (catalog.schema.table)
                    parts = table_name.split(".")
                    db_name = parts[0] if len(parts) > 1 else None
                    res = _discover_snowflake_tables(creds, None, database_name=db_name)
                elif datasource == DatasourceType.bigquery:
                    # Parse project_id from table_name (project.dataset.table)
                    parts = table_name.split(".")
                    project_id = parts[0] if len(parts) > 1 else None
                    res = _discover_bigquery_tables(creds, None, project_id=project_id)
                else: continue
                
                found = any(t.get("table_name") == table_name for t in res.get("tables", []))
                if found:
                    # Self-heal: update TableConfig if it exists
                    try:
                        env = get_settings().environment.value
                        cfg_item = get_config_store().get_table_config(env, datasource.value, table_name)
                        if cfg_item and cfg_item.get("config_json"):
                            config_json = cfg_item["config_json"]
                            if config_json.get("connection_id") != cid:
                                config_json["connection_id"] = cid
                                get_config_store().upsert_table_config(env, datasource.value, table_name, config_json)
                                logger.info(f"Self-healed connection_id to {cid} for {table_name}")
                    except: pass
                    return cid
            except Exception as probe_err:
                logger.debug(f"Probe failed for {cid}: {probe_err}")
                continue
            
        # Final fallback: use the first active connection if we couldn't confirm table existence
        return active_conns[0]["id"]
    except Exception as e:
        logger.warning(f"Probe block failed: {e}")
        return None

    logger.info(f"Deep probing connections for {datasource.value}/{table_name}...")
    try:
        conns = get_connections_store().list_connections(datasource.value)
        # Prioritize connected ones
        prospects = [c for c in conns if c.get("test_status") == "connected"]
        if not prospects:
            prospects = conns # Try all if none marked 'connected'
            
        found_id = None
        for conn_info in prospects:
            cid = conn_info["id"]
            try:
                creds = get_secret_store().load_secret(datasource.value, cid)
                if not creds: continue
                
                if datasource == DatasourceType.databricks:
                    from databricks import sql
                    # Use a short timeout for probing
                    with sql.connect(
                        server_hostname=creds.get("server_hostname") or creds.get("host"),
                        http_path=creds.get("http_path"),
                        access_token=creds.get("access_token") or creds.get("password")
                    ) as conn:
                        with conn.cursor() as cursor:
                            # Quick existence test
                            cursor.execute(f"SELECT 1 FROM {table_name} LIMIT 1")
                            cursor.fetchone()
                
                elif datasource == DatasourceType.snowflake:
                    from app.services.integrations.snowflake import normalize_snowflake_payload
                    from sqlalchemy import create_engine, text
                    from urllib.parse import quote_plus
                    
                    p = normalize_snowflake_payload(creds)
                    account = p.get("account")
                    user = quote_plus(p.get("user", ""))
                    password = quote_plus(p.get("password", ""))
                    if not all([account, user, password]): continue
                    
                    # Minimal connection string for probing
                    conn_str = f"snowflake://{user}:{password}@{account}"
                    engine = create_engine(conn_str)
                    with engine.connect() as conn:
                        # Existence check: we don't know the DB yet, so we try to parse it
                        # or just try a broad query if table name is fully qualified
                        conn.execute(text(f"SELECT 1 FROM {table_name} LIMIT 1"))
                        
                found_id = cid
                break
            except Exception:
                continue
                
        if found_id:
            logger.info(f"Self-healed connection association for {table_name} -> {found_id}")
            # 4. Self-Heal TableConfig
            try:
                from app.api.routes_rules import validate_table_config
                from app.services.config_store import load_table_config, save_table_config
                from app.domain.models import ExecutionEngine, TableConfig
                
                # Try to load existing and update
                item = get_config_store().get_table_config(env, datasource.value, table_name)
                if item and "config_json" in item:
                    config_json = item["config_json"]
                    config_json["connection_id"] = found_id
                    # Ensure it's valid TableConfig
                    if "rules" not in config_json: config_json["rules"] = []
                    if "execution_engine" not in config_json: config_json["execution_engine"] = "sql"
                    cfg = validate_table_config(config_json)
                else:
                    cfg = TableConfig(
                        table_name=table_name,
                        datasource=datasource,
                        execution_engine=ExecutionEngine.sql,
                        connection_id=found_id,
                        rules=[]
                    )
                save_table_config(cfg)
            except Exception as e:
                logger.warning(f"Failed to self-heal TableConfig for {table_name}: {e}")
            return found_id
            
    except Exception as e:
        logger.warning(f"Deep probe failed for {table_name}: {e}")
        
    # Final fallback: first active one
    try:
        conns = get_connections_store().list_connections(datasource.value)
        active = [c for c in conns if c.get("test_status") == "connected"]
        return active[0]["id"] if active else (conns[0]["id"] if conns else None)
    except:
        return None


@router.get("/{datasource}/discover")
def discover_tables(
    datasource: DatasourceType,
    database: str | None = Query(default=None, description="Optional database/catalog name to filter tables"),
    schema: str | None = Query(default=None, description="Optional schema name to filter tables"),
    connection_id: str | None = Query(default=None, description="Integration connection ID (required). Configure in Integrations tab."),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Discover tables from the datasource. Requires a tested integration connection.
    Returns empty list if no connection_id or connection not tested (no legacy credentials).
    """
    creds, conn_meta, err = _get_creds_for_discovery(datasource.value, connection_id)
    if err or not creds:
        return {
            "datasource": datasource.value,
            "database_filter": database,
            "schema_filter": schema,
            "tables": [],
            "count": 0,
            "message": err,
        }
    from app.services.catalog.connection_scope_filter import (
        _catalogs_from_connection_scope,
        filter_discovered_tables_by_connection_scope,
    )

    allowed_dbs = _catalogs_from_connection_scope(conn_meta) or list(
        conn_meta.get("allowed_databases") or []
    )

    if datasource == DatasourceType.databricks:
        discovery_result = _discover_databricks_tables(creds, schema, allowed_databases=allowed_dbs or None)
    elif datasource == DatasourceType.snowflake:
        discovery_result = _discover_snowflake_tables(
            creds, schema, database_name=database, allowed_databases=allowed_dbs or None
        )
    elif datasource == DatasourceType.bigquery:
        discovery_result = _discover_bigquery_tables(
            creds, schema, project_id=database, allowed_databases=allowed_dbs or None
        )
    else:
        return {
            "datasource": datasource.value,
            "database_filter": database,
            "schema_filter": schema,
            "tables": [],
            "count": 0,
        }

    tables = filter_discovered_tables_by_connection_scope(
        discovery_result.get("tables") or [], conn_meta
    )
    discovery_result["tables"] = tables
    discovery_result["count"] = len(tables)
    return discovery_result


def _discover_databricks_tables(creds: dict[str, Any], schema: str | None, allowed_databases: list[str] | None = None) -> dict[str, Any]:
    """Discover tables from Databricks using REST API (Unity Catalog)."""
    import logging
    from app.services.databricks_api import discover_tables_via_api
    
    logger = logging.getLogger(__name__)
    
    try:
        # Use REST API for table discovery
        # If multiple allowed_databases, we may need to iterate, but 
        # discover_tables_via_api might handle it or we can loop here.
        all_tables = []
        dbs = allowed_databases or [None]
        for db in dbs:
            tables = discover_tables_via_api(creds, schema, catalog=db)
            all_tables.extend(tables)
        
        return {
            "datasource": "databricks",
            "schema_filter": schema,
            "tables": all_tables,
            "count": len(all_tables),
        }
    except Exception as e:
        logger.warning(f"Databricks table discovery failed: {e}")
        return {
            "datasource": "databricks",
            "schema_filter": schema,
            "tables": [],
            "count": 0,
        }


def _discover_snowflake_tables(creds: dict[str, Any], schema: str | None, database_name: str | None = None, allowed_databases: list[str] | None = None) -> dict[str, Any]:
    """Discover tables from Snowflake using SQLAlchemy."""
    from app.services.integrations.snowflake import normalize_snowflake_payload
    from sqlalchemy import create_engine, text  # type: ignore
    
    p = normalize_snowflake_payload(creds)
    required = ["account", "user", "password"]
    missing = [k for k in required if not p.get(k)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required Snowflake credentials: {', '.join(missing)}",
        )
    
    # Build Snowflake connection string base
    from urllib.parse import quote_plus
    account = p["account"]
    user = quote_plus(p["user"])
    password = quote_plus(p["password"])
    warehouse = quote_plus(p.get("warehouse", "")) if p.get("warehouse") else ""
    role = quote_plus(p.get("role", "")) if p.get("role") else ""
    
    # Databases to probe
    dbs_to_probe = []
    if database_name:
        dbs_to_probe = [database_name]
    elif allowed_databases:
        dbs_to_probe = allowed_databases
    else:
        dbs_to_probe = [p.get("database", "")]
        
    all_tables: list[dict[str, Any]] = []
    
    for db in dbs_to_probe:
        if not db:
            continue
            
        encoded_database = quote_plus(db)
        conn_str_parts = [f"snowflake://{user}:{password}@{account}"]
        if warehouse:
            conn_str_parts.append(f"?warehouse={warehouse}")
        conn_str_parts.append(f"&database={encoded_database}" if "?" in conn_str_parts[-1] else f"?database={encoded_database}")
        if role:
            conn_str_parts.append(f"&role={role}" if "?" in conn_str_parts[-1] else f"?role={role}")
        
        conn_str = "".join(conn_str_parts)
        
        try:
            engine = create_engine(conn_str)
            with engine.connect() as conn:
                db_prefix = f'"{db}".'
                if schema:
                    result = conn.execute(
                        text(
                            f"""
                            SELECT table_schema, table_name 
                            FROM {db_prefix}information_schema.tables 
                            WHERE table_schema = :schema
                            AND table_type = 'BASE TABLE'
                            ORDER BY table_schema, table_name
                            """
                        ),
                        {"schema": schema},
                    )
                    for row in result:
                        table_schema = str(row[0])
                        table_name = str(row[1])
                        full_name = f"{db}.{table_schema}.{table_name}"
                        all_tables.append({
                            "table_name": full_name,
                            "schema": table_schema,
                            "name": table_name,
                            "database": db,
                        })
                else:
                    try:
                        result = conn.execute(
                            text(
                                f"""
                                SELECT table_catalog, table_schema, table_name 
                                FROM {db_prefix}information_schema.tables 
                                WHERE table_type = 'BASE TABLE'
                                ORDER BY table_catalog, table_schema, table_name
                                """
                            )
                        )
                        for row in result:
                            row_database = str(row[0]) if row[0] else db
                            table_schema = str(row[1]) if row[1] else "PUBLIC"
                            table_name = str(row[2]) if row[2] else ""
                            if table_name:
                                full_name = f"{row_database}.{table_schema}.{table_name}"
                                all_tables.append({
                                    "table_name": full_name,
                                    "schema": table_schema,
                                    "name": table_name,
                                    "database": row_database,
                                })
                    except Exception:
                        result = conn.execute(
                            text(
                                f"""
                                SELECT table_schema, table_name 
                                FROM {db_prefix}information_schema.tables 
                                WHERE table_type = 'BASE TABLE'
                                ORDER BY table_schema, table_name
                                """
                            )
                        )
                        for row in result:
                            table_schema = str(row[0]) if row[0] else "PUBLIC"
                            table_name = str(row[1]) if row[1] else ""
                            if table_name:
                                full_name = f"{db}.{table_schema}.{table_name}"
                                all_tables.append({
                                    "table_name": full_name,
                                    "schema": table_schema,
                                    "name": table_name,
                                    "database": db,
                                })
            engine.dispose()
        except Exception as e:
            logger.warning(f"Failed to discover Snowflake tables for db {db}: {e}")
            continue

    return {
        "datasource": "snowflake",
        "schema_filter": schema,
        "database_filter": database_name or (",".join(allowed_databases) if allowed_databases else None),
        "tables": all_tables,
        "count": len(all_tables),
    }


def _discover_bigquery_tables(creds: dict[str, Any], schema_filter: str | None, project_id: str | None = None, allowed_databases: list[str] | None = None) -> dict[str, Any]:
    """Discover tables from BigQuery using Google Cloud SDK."""
    import logging
    from google.cloud import bigquery
    from google.oauth2 import service_account
    
    logger = logging.getLogger(__name__)
    all_tables: list[dict[str, Any]] = []
    
    try:
        projects = []
        if project_id:
            projects = [project_id]
        elif allowed_databases:
            projects = allowed_databases
        else:
            projects = [creds.get("project_id")]
            
        sa_json = creds.get("service_account_json")
        for project in projects:
            if not project:
                continue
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
                    
                datasets = list(client.list_datasets())
                for dataset in datasets:
                    if schema_filter and dataset.dataset_id != schema_filter:
                        continue
                    
                    bq_tables = list(client.list_tables(dataset.dataset_id))
                    for table in bq_tables:
                        full_name = f"{dataset.project}.{dataset.dataset_id}.{table.table_id}"
                        all_tables.append({
                            "table_name": full_name,
                            "schema": dataset.dataset_id,
                            "name": table.table_id,
                            "database": dataset.project,
                        })
            except Exception as e:
                logger.warning(f"BigQuery discovery failed for project {project}: {e}")
                
        return {
            "datasource": "bigquery",
            "schema_filter": schema_filter,
            "tables": all_tables,
            "count": len(all_tables),
        }
    except Exception as e:
        logger.warning(f"BigQuery table discovery failed: {e}")
        return {
            "datasource": "bigquery",
            "schema_filter": schema_filter,
            "tables": [],
            "count": 0,
        }


class SyncTablesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: Optional[str] = Field(default=None, description="Integration connection ID (required). Configure and test in Integrations tab.")
    database: Optional[str] = Field(default=None, description="Optional database/catalog name to filter tables")
    schema_filter: Optional[str] = Field(default=None, description="Optional schema name to filter tables", alias="schema")
    create_configs: bool = Field(default=False, description="If true, create minimal table configs for discovered tables")


@router.post("/{datasource}/sync")
def sync_tables_from_datasource(
    datasource: DatasourceType,
    body: SyncTablesRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_admin),
) -> dict[str, Any]:
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="SYNC_TABLES",
        resource_type="DATASOURCE",
        resource_id=datasource.value,
        details={"connection_id": body.connection_id}
    )

    """
    Discover tables from the datasource and optionally create table configs.
    Requires a tested integration connection (connection_id). No legacy credentials.
    """
    import logging
    logger = logging.getLogger(__name__)

    creds, conn_meta, err = _get_creds_for_discovery(datasource.value, body.connection_id)
    if err or not creds:
        return {
            "datasource": datasource.value,
            "schema_filter": body.schema_filter,
            "tables": [],
            "count": 0,
            "configs_created": 0 if body.create_configs else None,
            "message": err,
        }

    from app.services.catalog.connection_scope_filter import (
        _catalogs_from_connection_scope,
        filter_discovered_tables_by_connection_scope,
    )

    # Discover tables (respect integration connection scope)
    allowed_dbs = _catalogs_from_connection_scope(conn_meta) or list(
        conn_meta.get("allowed_databases") or []
    )

    if datasource == DatasourceType.databricks:
        discovery_result = _discover_databricks_tables(
            creds, body.schema_filter, allowed_databases=allowed_dbs or None
        )
    elif datasource == DatasourceType.snowflake:
        discovery_result = _discover_snowflake_tables(
            creds, body.schema_filter, database_name=body.database, allowed_databases=allowed_dbs or None
        )
    elif datasource == DatasourceType.bigquery:
        discovery_result = _discover_bigquery_tables(
            creds, body.schema_filter, project_id=body.database, allowed_databases=allowed_dbs or None
        )
    else:
        return {
            "datasource": datasource.value,
            "schema_filter": body.schema_filter,
            "tables": [],
            "count": 0,
            "configs_created": 0 if body.create_configs else None,
        }

    tables = filter_discovered_tables_by_connection_scope(
        discovery_result.get("tables") or [], conn_meta
    )
    logger.info(
        "Discovered %s tables from %s after connection scope filter",
        len(tables),
        datasource.value,
    )

    # Filter discovered tables by user RBAC scope
    if not RbacScopeService.is_super_admin(current_user):
        connection_name = conn_meta.get("connection_name") if conn_meta else None
        filtered = []
        for t in tables:
            t_name = (t.get("table_name") or t.get("name") or "").strip()
            if t_name and RbacScopeService.table_allowed(
                current_user,
                datasource.value,
                body.connection_id,
                connection_name,
                t_name,
            ):
                filtered.append(t)
        tables = filtered
        logger.info(f"Filtered to {len(tables)} tables for user {current_user.username}")

    created_count = 0

    
    # Optionally create minimal configs for discovered tables.
    if body.create_configs and tables:
        env = get_settings().environment.value
        from app.domain.models import ExecutionEngine, TableConfig
        
        # Determine execution engine based on datasource
        execution_engine = ExecutionEngine.sql  # Default to SQL for both Databricks and Snowflake
        
        for table_info in tables:
            table_name = table_info.get("table_name", "")
            if not table_name:
                logger.warning(f"Skipping table_info with missing table_name: {table_info}")
                continue
            
            # Check if config already exists
            try:
                existing = get_config_store().get_table_config(env, datasource.value, table_name)
                if existing:
                    logger.debug(f"Config already exists for {table_name}, skipping")
                    continue  # Skip if config already exists
            except Exception as e:
                logger.warning(f"Error checking existing config for {table_name}: {e}")
                pass  # Continue if check fails
            
            # Create minimal table config.
            try:
                minimal_config = TableConfig(
                    table_name=table_name,
                    datasource=datasource,
                    execution_engine=execution_engine,
                    connection_id=body.connection_id,
                    rules=[],  # Empty rules list - user can add rules later
                )
                get_config_store().upsert_table_config(env, datasource.value, table_name, minimal_config.model_dump(mode="json"))
                created_count += 1
                logger.info(f"Created config for {table_name} (datasource: {datasource.value})")
            except Exception as e:
                # Best-effort: continue if one fails
                logger.error(f"Failed to create config for {table_name}: {e}", exc_info=True)
                pass
    
    response = {
        "datasource": datasource.value,
        "schema_filter": body.schema_filter,
        "tables": tables,
        "count": len(tables),
        "configs_created": created_count if body.create_configs else None,
    }

    if body.connection_id:
        from app.services.catalog.catalog_scanner_service import run_catalog_scan_background

        try:
            get_connections_store().update_catalog_metadata(
                datasource.value,
                body.connection_id,
                scan_status="running",
            )
        except Exception:
            pass
        background_tasks.add_task(
            run_catalog_scan_background,
            datasource.value,
            body.connection_id,
            "sync",
        )
        response["catalog_scan"] = "queued"

    return response


@router.get("/{datasource}/{table_name}/columns")
def list_table_columns(
    datasource: DatasourceType,
    table_name: str,
    connection_id: str | None = Query(None, description="Integration connection ID. If omitted, uses the one saved with table config."),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:

    """
    Best-effort column discovery for rule builder UX.
    Uses DESCRIBE TABLE or information_schema.
    """
    env = get_settings().environment.value
    
    # 1. Resolve connection_id dynamically (Probing + Self-Healing)
    connection_id = _resolve_connection_id_dynamically(datasource, table_name, connection_id)
            
    if not connection_id:
        return {
            "datasource": datasource.value,
            "table_name": table_name,
            "columns": [],
            "error": f"No connection_id provided and no connection found for {datasource.value}.",
        }

    # Scope isolation check
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        # Get connection name for better matching in AuthzService (scopes often use names)
        conn = get_connections_store().get_connection(datasource.value, connection_id)
        connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user, datasource.value, connection_id, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )


    from app.domain.models import ExecutionEngine, TableConfig
    from app.services.platform.store_factory import get_connections_store
    
    cfg = None
    try:
        env = get_settings().environment.value
        item = get_config_store().get_table_config(env, datasource.value, table_name)
        
        if not item or not isinstance(item.get("config_json"), dict):
            # Fallback: Create a "virtual" config for dynamic discovery if datasource is SQL-compatible
            if datasource in [DatasourceType.databricks, DatasourceType.snowflake, DatasourceType.bigquery]:
                cfg = TableConfig(
                    table_name=table_name,
                    datasource=datasource,
                    execution_engine=ExecutionEngine.sql,
                    rules=[],
                )
            else:
                raise HTTPException(
                    status_code=404, 
                    detail=f"Table config not found for {datasource.value}/{table_name}. "
                           f"Ensure the table has been synced and a config exists."
                )
        else:
            cfg = validate_table_config(item["config_json"])
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        # Fallback to virtual config even on configuration errors if it's a known SQL datasource
        if datasource in [DatasourceType.databricks, DatasourceType.snowflake]:
            cfg = TableConfig(
                table_name=table_name,
                datasource=datasource,
                execution_engine=ExecutionEngine.sql,
                rules=[],
            )
        else:
            logger.warning(f"Config lookup failed for {table_name}: {e}")
            return {
                "datasource": datasource.value,
                "table_name": table_name,
                "columns": [],
                "error": "Configuration lookup failed.",
                "details": str(e),
            }

    # Use the path parameter as the introspection key (UI selection); stored config.table_name can drift.
    if cfg.table_name != table_name:
        cfg = cfg.model_copy(update={"table_name": table_name})

    # Only SQL engines can be introspected in a portable way here.
    if cfg.execution_engine != ExecutionEngine.sql:
        return {
            "datasource": datasource.value,
            "table_name": table_name,
            "columns": [],
            "note": f"Column discovery not supported for execution_engine='{cfg.execution_engine.value}'.",
        }

    # For Databricks, use direct connector (more reliable than SQLAlchemy dialect)
    if datasource == DatasourceType.databricks:
        try:
            from app.services.platform.store_factory import get_secret_store
            from app.services.integrations.databricks import normalize_databricks_payload

            creds = get_secret_store().load_secret("databricks", connection_id)
            if not creds:
                return {
                    "datasource": datasource.value,
                    "table_name": table_name,
                    "columns": [],
                    "error": f"No credentials found for Databricks connection_id={connection_id}. Save credentials in the Integrations tab first.",
                }
            
            normalized = normalize_databricks_payload(creds)
            required = ["server_hostname", "http_path", "access_token"]
            if not all(normalized.get(k) for k in required):
                return {
                    "datasource": datasource.value,
                    "table_name": table_name,
                    "columns": [],
                    "error": "Missing required Databricks credentials (server_hostname, http_path, access_token).",
                }

            creds_for_rest = {**dict(creds), **normalized}
            try:
                from app.services.databricks_api import get_unity_catalog_table_schema_rest

                uc_cols = get_unity_catalog_table_schema_rest(creds_for_rest, table_name)
                if uc_cols and uc_cols.get("columns"):
                    return {
                        "datasource": datasource.value,
                        "table_name": table_name,
                        "columns": uc_cols["columns"],
                        "columns_details": uc_cols.get("columns_details", []),
                    }
            except Exception as uc_err:
                logger.debug("Unity Catalog REST column list skipped: %s", uc_err)

            # DYNAMIC RESOLUTION: Absolute Path (Table) > Session Scope (Integration)
            from databricks import sql  # type: ignore

            fq_parts_early = [p.strip() for p in table_name.strip().strip(".").split(".") if p.strip()]
            if fq_parts_early:
                try:
                    fq_q = ".".join(f"`{p}`" for p in fq_parts_early)
                    with sql.connect(
                        server_hostname=normalized["server_hostname"],
                        http_path=normalized["http_path"],
                        access_token=normalized["access_token"],
                    ) as conn_ns:
                        with conn_ns.cursor() as cur_ns:
                            cur_ns.execute(f"DESCRIBE TABLE {fq_q}")
                            simple_cols = _parse_databricks_describe_simple_rows(cur_ns.fetchall())
                            if simple_cols:
                                return {
                                    "datasource": datasource.value,
                                    "table_name": table_name,
                                    "columns": [c["name"] for c in simple_cols],
                                    "columns_details": simple_cols,
                                }
                except Exception as ns_err:
                    logger.debug("Unscoped Databricks DESCRIBE failed for %s: %s", table_name, ns_err)

            from app.services.execution.engine_factory import _split_table_parts
            # Use the path requested by the client (matches selected table in UI / config store key).
            c_orig, s_orig, _ = _split_table_parts(table_name)
            
            # Use credentials as fallback scope
            catalog = c_orig or creds.get("catalog")
            schema = s_orig or creds.get("schema")

            with sql.connect(
                server_hostname=normalized["server_hostname"],
                http_path=normalized["http_path"],
                access_token=normalized["access_token"],
                catalog=catalog,
                schema=schema
            ) as conn:
                with conn.cursor() as cur:
                    parts = [p.strip() for p in table_name.strip().strip(".").split(".") if p.strip()]
                    if not parts:
                        parts = [table_name.strip()]

                    # When session catalog/schema match the FQN, DESCRIBE with the leaf only avoids UC double-scoping.
                    if len(parts) == 3:
                        c_part, s_part, t_leaf = parts[0], parts[1], parts[2]
                        if (
                            catalog
                            and schema
                            and str(c_part).casefold() == str(catalog).casefold()
                            and str(s_part).casefold() == str(schema).casefold()
                        ):
                            quoted_table = f"`{t_leaf}`"
                        else:
                            quoted_table = ".".join(f"`{p}`" for p in parts)
                    elif len(parts) >= 2:
                        quoted_table = ".".join(f"`{p}`" for p in parts)
                    else:
                        quoted_table = f"`{parts[0]}`"

                    cur.execute(f"DESCRIBE TABLE EXTENDED {quoted_table}")
                    rows = cur.fetchall() or []

                    columns_info = []
                    current_section = "COLUMNS"
                    partition_cols = []
                    cluster_cols = []

                    for row in rows:
                        if not row or not row[0]:
                            continue
                        col_name = str(row[0]).strip()
                        data_type = str(row[1]).strip() if len(row) > 1 else ""

                        if col_name.startswith("#"):
                            if "Partition Information" in col_name:
                                current_section = "PARTITIONS"
                            elif "Clustering Information" in col_name:
                                current_section = "CLUSTERS"
                            elif "Detailed Table Information" in col_name:
                                current_section = "METADATA"
                            continue

                        if col_name.lower() in ["col_name", "data_type", "comment"]:
                            continue

                        if current_section == "COLUMNS":
                            columns_info.append(
                                {
                                    "name": col_name,
                                    "type": data_type.lower(),
                                    "is_partition": False,
                                    "is_cluster": False,
                                }
                            )
                        elif current_section == "PARTITIONS":
                            partition_cols.append(col_name)
                            for c in columns_info:
                                if str(c["name"]).lower() == str(col_name).lower():
                                    c["is_partition"] = True
                        elif current_section == "CLUSTERS":
                            cluster_cols.append(col_name)
                            for c in columns_info:
                                if str(c["name"]).lower() == str(col_name).lower():
                                    c["is_cluster"] = True

                    if columns_info:
                        logger.info(
                            "Discovered %s cols (parts=%s, clusters=%s) for %s",
                            len(columns_info),
                            len(partition_cols),
                            len(cluster_cols),
                            table_name,
                        )
                        return {
                            "datasource": datasource.value,
                            "table_name": table_name,
                            "columns": [c["name"] for c in columns_info],
                            "columns_details": columns_info,
                            "partition_cols": partition_cols,
                            "cluster_cols": cluster_cols,
                        }

                    # DESCRIBE EXTENDED layout varies by runtime; plain DESCRIBE is often more stable.
                    if not columns_info:
                        try:
                            cur.execute(f"DESCRIBE TABLE {quoted_table}")
                            columns_info = _parse_databricks_describe_simple_rows(cur.fetchall())
                        except Exception:
                            pass

                    if columns_info:
                        return {
                            "datasource": datasource.value,
                            "table_name": table_name,
                            "columns": [c["name"] for c in columns_info],
                            "columns_details": columns_info,
                            "partition_cols": [],
                            "cluster_cols": [],
                        }

                    # Fallback: information_schema (case-insensitive); only return if rows found so SQLAlchemy path can run.
                    if len(parts) == 3:
                        cat_q, sch_q, tbl_q = parts[0], parts[1], parts[2]
                        cur.execute(
                            f"""
                            SELECT column_name
                            FROM `{cat_q}`.information_schema.columns
                            WHERE lower(table_catalog) = lower(?)
                              AND lower(table_schema) = lower(?)
                              AND lower(table_name) = lower(?)
                            ORDER BY ordinal_position
                            """,
                            (cat_q, sch_q, tbl_q),
                        )
                    elif len(parts) == 2:
                        sch_q, tbl_q = parts[0], parts[1]
                        cur.execute(
                            """
                            SELECT column_name
                            FROM information_schema.columns
                            WHERE lower(table_schema) = lower(?) AND lower(table_name) = lower(?)
                            ORDER BY ordinal_position
                            """,
                            (sch_q, tbl_q),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT column_name
                            FROM information_schema.columns
                            WHERE lower(table_name) = lower(?)
                            ORDER BY ordinal_position
                            """,
                            (parts[0],),
                        )

                    rows = cur.fetchall() or []
                    cols = [str(row[0]) for row in rows if row and row[0]]
                    if cols:
                        return {"datasource": datasource.value, "table_name": table_name, "columns": cols}
                    
        except ImportError:
            # databricks-sql-connector not available, fall through to SQLAlchemy
            pass
        except Exception as e:
            logger.warning(
                "Direct Databricks connector failed for %s: %s", table_name, e, exc_info=True
            )
            # Fall through to SQLAlchemy approach

    if datasource == DatasourceType.snowflake:
        try:
            from app.services.platform.store_factory import get_secret_store
            from app.services.warehouse_column_discovery import list_snowflake_columns_native

            creds_sf = get_secret_store().load_secret("snowflake", connection_id)
            if creds_sf:
                native_sf = list_snowflake_columns_native(creds_sf, table_name)
                if native_sf and native_sf.get("columns"):
                    return {
                        "datasource": datasource.value,
                        "table_name": table_name,
                        "columns": native_sf["columns"],
                        "columns_details": native_sf.get("columns_details", []),
                    }
        except Exception as e:
            logger.debug("Snowflake native column discovery skipped: %s", e)

    # BigQuery: client.get_table + dataset INFORMATION_SCHEMA (see warehouse_column_discovery)
    if datasource == DatasourceType.bigquery:
        try:
            from app.services.platform.store_factory import get_secret_store
            from app.services.warehouse_column_discovery import list_bigquery_columns_native

            creds_bq = get_secret_store().load_secret("bigquery", connection_id)
            if not creds_bq:
                return {
                    "datasource": datasource.value,
                    "table_name": table_name,
                    "columns": [],
                    "error": f"No credentials found for BigQuery connection_id={connection_id}.",
                }
            native_bq = list_bigquery_columns_native(creds_bq, table_name)
            if native_bq and native_bq.get("columns"):
                out: dict[str, Any] = {
                    "datasource": datasource.value,
                    "table_name": table_name,
                    "columns": native_bq["columns"],
                    "columns_details": native_bq.get("columns_details", []),
                }
                if "partition_cols" in native_bq:
                    out["partition_cols"] = native_bq["partition_cols"]
                if "cluster_cols" in native_bq:
                    out["cluster_cols"] = native_bq["cluster_cols"]
                return out
        except Exception as e:
            logger.warning("BigQuery native column listing failed for %s: %s", table_name, e)
            # Fall through to SQLAlchemy approach

    # Build SQLAlchemy engine via execution wiring (for Snowflake or Databricks fallback).
    try:
        from app.services.execution.engine_factory import create_execution_engine
        from app.services.execution.sql_engine import SqlExecutionEngine
        from sqlalchemy import text  # type: ignore

        eng = create_execution_engine(cfg, connection_id=connection_id)
        if not isinstance(eng, SqlExecutionEngine):
            return {
                "datasource": datasource.value,
                "table_name": table_name,
                "columns": [],
                "note": "Column discovery not supported for this engine.",
            }

        # Parse table name: handle both two-part (schema.table) and three-part (catalog.schema.table) formats
        parts = table_name.split(".")
        schema = None
        catalog = None
        table = table_name
        
        if len(parts) == 3:
            # Three-part: catalog.schema.table (e.g., Databricks Unity Catalog)
            catalog, schema, table = parts
        elif len(parts) == 2:
            # Two-part: schema.table
            schema, table = parts
        # else: single part (table only) - use as-is

        # Use ILIKE to reduce case-sensitivity issues across warehouses.
        # For Databricks Unity Catalog, we may need to query by catalog as well
        if catalog and schema:
            # Three-part name: try with catalog and schema
            # CRITICAL: prefix information_schema with catalog name if provided
            prefix = ""
            if datasource == DatasourceType.snowflake:
                prefix = f'"{catalog}".'
            elif datasource == DatasourceType.databricks:
                prefix = f"`{catalog}`."
            
            sql = text(
                f"SELECT column_name FROM {prefix}information_schema.columns "
                "WHERE table_catalog ILIKE :catalog AND table_schema ILIKE :schema AND table_name ILIKE :table "
                "ORDER BY ordinal_position"
            )
            params = {"catalog": catalog, "schema": schema, "table": table}
        elif schema:
            # Two-part name: schema.table
            sql = text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema ILIKE :schema AND table_name ILIKE :table "
                "ORDER BY ordinal_position"
            )
            params = {"schema": schema, "table": table}
        else:
            # Single part: table only
            sql = text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name ILIKE :table "
                "ORDER BY ordinal_position"
            )
            params = {"table": table}

        engine = eng._get_engine()  # noqa: SLF001 (internal; OK for API helper)
        columns_info: list[dict[str, Any]] = []

        # Change SQL to fetch types
        sql_str = str(sql).replace("SELECT column_name", "SELECT column_name, data_type")
        sql = text(sql_str)

        with engine.connect() as conn:
            try:
                res = conn.execute(sql, params)
                for r in res.fetchall():
                    if r and r[0] is not None:
                         columns_info.append({
                             "name": str(r[0]),
                             "type": str(r[1]).lower() if len(r) > 1 else "unknown",
                             "is_partition": False,
                             "is_cluster": False
                         })
                if columns_info:
                    logger.info(f"Found {len(columns_info)} columns for {table_name} via information_schema")
            except Exception as query_err:
                logger.debug(f"information_schema query failed for {table_name}: {query_err}")
                
                # Fallback 1: try without catalog for three-part names
                if catalog and schema:
                    try:
                        fallback_sql = text(
                            "SELECT column_name, data_type FROM information_schema.columns "
                            "WHERE table_schema ILIKE :schema AND table_name ILIKE :table "
                            "ORDER BY ordinal_position"
                        )
                        fallback_params = {"schema": schema, "table": table}
                        res = conn.execute(fallback_sql, fallback_params)
                        for r in res.fetchall():
                             if r and r[0] is not None:
                                 columns_info.append({
                                     "name": str(r[0]),
                                     "type": str(r[1]).lower() if len(r) > 1 else "unknown",
                                     "is_partition": False,
                                     "is_cluster": False
                                 })
                        if columns_info:
                            logger.info(f"Found {len(columns_info)} columns for {table_name} via fallback (schema+table)")
                    except Exception as fallback_err:
                        logger.debug(f"Fallback query also failed: {fallback_err}")
                        
                        # Fallback 2: try with just table name
                        try:
                            simple_sql = text(
                                "SELECT column_name, data_type FROM information_schema.columns "
                                "WHERE table_name ILIKE :table "
                                "ORDER BY ordinal_position"
                            )
                            simple_params = {"table": table}
                            res = conn.execute(simple_sql, simple_params)
                            for r in res.fetchall():
                                 if r and r[0] is not None:
                                     columns_info.append({
                                         "name": str(r[0]),
                                         "type": str(r[1]).lower() if len(r) > 1 else "unknown",
                                         "is_partition": False,
                                         "is_cluster": False
                                     })
                            if columns_info:
                                logger.info(f"Found {len(columns_info)} columns for {table_name} via simple query")
                        except Exception as simple_err:
                            logger.debug(f"Simple query also failed: {simple_err}")
                
                # Fallback 3: For Databricks/Snowflake, try DESCRIBE TABLE (most reliable)
                if not columns_info and datasource in [DatasourceType.databricks, DatasourceType.snowflake]:
                    try:
                        # DESCRIBE TABLE works reliably for both Databricks and Snowflake
                        qualified_name = table_name
                        if datasource == DatasourceType.snowflake:
                            parts = table_name.split(".")
                            qualified_name = ".".join([f'"{p}"' for p in parts])
                        elif datasource == DatasourceType.databricks:
                            parts = table_name.split(".")
                            qualified_name = ".".join([f"`{p}`" for p in parts])

                        describe_sql = text(f"DESCRIBE TABLE {qualified_name}")
                        res = conn.execute(describe_sql)
                        rows = res.fetchall()
                        
                        # Parsing logic similar to Databricks direct connector (for cross-engine consistency)
                        current_section = "COLUMNS"
                        for row in rows:
                            if not row or not row[0]: continue
                            col_name = str(row[0]).strip()
                            data_type = str(row[1]).strip() if len(row) > 1 else ""
                            
                            if col_name.startswith("#"):
                                if "Partition Information" in col_name: current_section = "PARTITIONS"
                                elif "Clustering Information" in col_name: current_section = "CLUSTERS"
                                continue
                            if col_name.lower() in ["col_name", "data_type", "comment"]: continue
                            
                            if current_section == "COLUMNS":
                                columns_info.append({"name": col_name, "type": data_type.lower(), "is_partition": False, "is_cluster": False})
                            elif current_section == "PARTITIONS":
                                for c in columns_info: 
                                    if c["name"] == col_name: c["is_partition"] = True
                            elif current_section == "CLUSTERS":
                                for c in columns_info: 
                                    if c["name"] == col_name: c["is_cluster"] = True
                        
                        # Snowflake-specific: Clustering keys are not in DESCRIBE TABLE sections
                        if datasource == DatasourceType.snowflake and columns_info:
                            try:
                                # Fetch clustering key from information_schema
                                ck_sql = text(
                                    "SELECT clustering_key FROM information_schema.tables "
                                    "WHERE table_schema ILIKE :schema AND table_name ILIKE :table"
                                )
                                ck_res = conn.execute(ck_sql, {"schema": schema or 'public', "table": table})
                                ck_row = ck_res.fetchone()
                                if ck_row and ck_row[0]:
                                    ck_str = str(ck_row[0]).upper()
                                    for c in columns_info:
                                        if c["name"].upper() in ck_str:
                                            c["is_cluster"] = True
                            except Exception as ck_err:
                                logger.debug(f"Snowflake clustering_key look-up failed: {ck_err}")

                        if columns_info:
                            logger.info(f"Found {len(columns_info)} columns for {table_name} via DESCRIBE TABLE")
                    except Exception as describe_err:
                        logger.debug(f"DESCRIBE TABLE also failed: {describe_err}")
                
                # If still no columns, raise the original error
                if not columns_info:
                    raise query_err
                    
        eng.close()
        return {
            "datasource": datasource.value, 
            "table_name": table_name, 
            "columns": [c["name"] for c in columns_info],
            "columns_details": columns_info,
            "partition_cols": [c["name"] for c in columns_info if c["is_partition"]],
            "cluster_cols": [c["name"] for c in columns_info if c["is_cluster"]]
        }
    except HTTPException:
        raise
    except Exception as e:
        # Best-effort only: do not hard-fail rule builder.
        logger.warning(
            "Column discovery failed for %s/%s: %s", datasource.value, table_name, e, exc_info=True
        )
        err_msg = str(e)
        hint = column_discovery_error_hint(datasource.value, err_msg)
        return {
            "datasource": datasource.value,
            "table_name": table_name,
            "columns": [],
            "error": hint or "Column discovery failed.",
            "details": err_msg,
        }


@router.get("/{datasource}/{table_name}/column-suggestions")
def get_column_suggestions(
    datasource: DatasourceType,
    table_name: str,
    column_name: str,
    connection_id: str | None = Query(None),
    limit: int = Query(50),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Retrieve distinct values and smart suggestions for a column to assist rule creation.
    Prioritizes most recent values for partition columns.
    """
    connection_id = _resolve_connection_id_dynamically(datasource, table_name, connection_id)
    if not connection_id:
        return {"values": [], "suggestions": [], "error": "No connection found."}

    # Scope Check
    if not RbacScopeService.is_super_admin(current_user):
        connection_name = None
        from app.services.platform.store_factory import get_connections_store
        conn = get_connections_store().get_connection(datasource.value, connection_id)
        connection_name = conn.get("connection_name") if conn else None
        
        if not RbacScopeService.table_allowed(current_user, datasource.value, connection_id, connection_name, table_name):
            raise HTTPException(status_code=403, detail=f"Access to table '{table_name}' is forbidden.")

    from app.services.platform.store_factory import get_secret_store
    creds = get_secret_store().load_secret(datasource.value, connection_id)
    if not creds:
        return {"values": [], "suggestions": [], "error": "Credentials not found."}

    values = []
    suggestions = []
    
    col_upper = column_name.upper()
    is_date_col = any(k in col_upper for k in ["DATE", "DAY", "TIME", "TS", "CREATED", "UPDATED"])

    if is_date_col:
        if datasource == DatasourceType.databricks:
            suggestions.extend([
                {"label": "Today", "value": "current_date()"},
                {"label": "Yesterday", "value": "date_sub(current_date(), 1)"},
                {"label": "Last 7 Days (SQL condition)", "value": f"`{column_name}` >= date_sub(current_date(), 7)"},
            ])
        elif datasource == DatasourceType.snowflake:
             suggestions.extend([
                {"label": "Today", "value": "CURRENT_DATE()"},
                {"label": "Yesterday", "value": "DATEADD(day, -1, CURRENT_DATE())"},
            ])
            
    if datasource == DatasourceType.databricks:
        from databricks import sql as dbsql
        from app.services.integrations.databricks import normalize_databricks_payload
        p = normalize_databricks_payload(creds)
        try:
            with dbsql.connect(server_hostname=p["server_hostname"], http_path=p["http_path"], access_token=p["access_token"]) as conn:
                with conn.cursor() as cur:
                    is_partition = False
                    try:
                        cur.execute(f"DESCRIBE TABLE {table_name}")
                        rows = cur.fetchall()
                        header_found = False
                        for r in rows:
                            if r and r[0] and "# Partition Information" in str(r[0]): header_found = True
                            if header_found and r[0] and str(r[0]).strip() == column_name:
                                is_partition = True
                                break
                    except: pass
                    
                    order_by = f"ORDER BY `{column_name}` DESC" if is_partition or is_date_col else ""
                    cur.execute(f"SELECT DISTINCT `{column_name}` FROM {table_name} {order_by} LIMIT {limit}")
                    values = [row[0] for row in cur.fetchall() if row[0] is not None]
        except Exception as e:
            logger.warning(f"Suggestion fetch failed: {e}")

    return {
        "datasource": datasource.value,
        "table_name": table_name,
        "column_name": column_name,
        "values": values,
        "suggestions": suggestions,
    }

@router.post("/config/upload")
def upload_table_config(
    body: UploadConfigRequest,
    current_user: User = Depends(require_admin)
) -> dict[str, Any]:
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="UPLOAD_CONFIG",
        resource_type="TABLE_CONFIG",
        resource_id=body.table_name,
        details={"datasource": body.datasource.value}
    )

    try:
        parsed = parse_config_text(body.config_text, body.format)
    except Exception as e:
        raise HTTPException(status_code=400, detail={"message": f"Unable to parse {body.format}.", "error": str(e)})

    # Allow config to omit datasource/table_name; inject from request.
    if "datasource" in parsed and parsed["datasource"] != body.datasource.value:
        raise HTTPException(status_code=400, detail={"message": "datasource mismatch between request and config_text."})
    if "table_name" in parsed and parsed["table_name"] != body.table_name:
        raise HTTPException(status_code=400, detail={"message": "table_name mismatch between request and config_text."})

    parsed["datasource"] = body.datasource.value
    parsed["table_name"] = body.table_name

    # Scope isolation
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        # Note: can't easily get connection_id from body as it might be in config_text
        cid = parsed.get("connection_id")

        connection_name = None
        if cid:
            conn = get_connections_store().get_connection(body.datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            body.datasource.value,
            cid,
            connection_name,
            body.table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {body.datasource.value} table '{body.table_name}' is not allowed for your account."
            )


    env = get_settings().environment.value

    # Merge: append new rules to existing config and skip duplicates by rule_id
    if body.merge:
        existing_item = get_config_store().get_table_config(env, body.datasource.value, body.table_name)
        existing_rules: list[dict[str, Any]] = []
        if existing_item and isinstance(existing_item.get("config_json"), dict):
            existing_cfg = existing_item["config_json"]
            existing_rules = list(existing_cfg.get("rules") or [])
        new_rules_raw = parsed.get("rules") or []
        existing_ids = {str(r.get("rule_id")) for r in existing_rules if r.get("rule_id")}
        for r in new_rules_raw:
            rid = r.get("rule_id")
            if rid and str(rid) not in existing_ids:
                existing_rules.append(r)
                existing_ids.add(str(rid))
        parsed["rules"] = existing_rules
        # Preserve execution_engine and other top-level keys from existing config
        if existing_item and isinstance(existing_item.get("config_json"), dict):
            existing_cfg = existing_item["config_json"]
            for key in ("execution_engine", "partition"):
                if key in existing_cfg and key not in parsed:
                    parsed[key] = existing_cfg[key]
    if parsed.get("execution_engine") is None:
        parsed["execution_engine"] = "sql"

    try:
        cfg = validate_table_config(parsed)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=_clean_schema_error(str(e)))

    from app.services.rule_identity_service import collect_all_rule_ids_in_env, prepare_rules_for_create

    id_pool = collect_all_rule_ids_in_env(env)
    cfg = cfg.model_copy(
        update={"rules": prepare_rules_for_create(cfg.rules, source="config", existing_ids=id_pool)}
    )

    _stamp_missing_rule_creators(cfg, current_user.username)

    # Persist in config store (increments version)
    try:
        stored_item = get_config_store().upsert_table_config(env, body.datasource.value, body.table_name, cfg.model_dump(mode="json"))
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store config.", "error": str(e)})

    return {
        "status": "success",
        "message": "Config saved." + (" Rules merged with existing (duplicates skipped)." if body.merge else ""),
        "version": stored_item.get("version") if isinstance(stored_item, dict) else None,
        "updated_at": stored_item.get("updated_at") if isinstance(stored_item, dict) else None,
    }


@router.get("/{datasource}/{table_name}/config")
def get_table_config(
    datasource: DatasourceType, 
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:

    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")
    cfg = validate_table_config(item["config_json"])
    
    # Scope isolation
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    payload = cfg.model_dump(mode="json")
    payload["rules"] = _dq_rules_with_editable_metadata(current_user, cfg.rules)
    return {
        **payload,
        "version": item.get("version"),
        "updated_at": item.get("updated_at"),
        "updated_by": item.get("updated_by"),
    }


@router.get("/{datasource}/{table_name}/rules")
def list_rules(
    datasource: DatasourceType, 
    table_name: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    connection_id = _normalize_connection_id(connection_id)
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)

    # Fallback: if not found with connection_id, try without (handles connection_id mismatch)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)

    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")

    cfg = validate_table_config(item["config_json"])

    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    return {
        "table_name": cfg.table_name,
        "datasource": cfg.datasource.value,
        "connection_id": cfg.connection_id,
        "version": item.get("version"),
        "updated_at": item.get("updated_at"),
        "rules": _dq_rules_with_editable_metadata(current_user, cfg.rules),
    }


class BatchRuleRequest(BaseModel):
    rules: list[RuleConfig]
    connection_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_incoming_rules(cls, data: Any) -> Any:
        from app.services.suggest_rules_schema import normalize_rule_payload_for_registry

        if not isinstance(data, dict):
            return data
        rules = data.get("rules")
        if not isinstance(rules, list):
            return data
        normalized = dict(data)
        normalized["rules"] = [normalize_rule_payload_for_registry(r) for r in rules]
        return normalized


@router.post("/{datasource}/{table_name}/rules/batch")
def add_rules_batch(
    datasource: DatasourceType, 
    table_name: str, 
    request: BatchRuleRequest,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="BATCH_CREATE_RULES",
        resource_type="DQ_RULE",
        resource_id=table_name,
        details={"count": len(request.rules), "datasource": datasource.value}
    )

    env = get_settings().environment.value
    cid = _normalize_connection_id(request.connection_id)
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=cid)

    # Resolve connection_id for authorization
    if not cid and item and isinstance(item.get("config_json"), dict):
        cid = item["config_json"].get("connection_id")
    
    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        # If still no connection_id, maybe resolve dynamically
        if not cid:
            cid = _resolve_connection_id_dynamically(datasource, table_name, None)

        connection_name = None
        if cid:
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    rules_to_add = request.rules
    if not rules_to_add:
        return {"status": "success", "count": 0}

    from app.services.ge_ai_contract import rule_config_kwargs_executable

    sanitized_rules: list[RuleConfig] = []
    skipped: list[str] = []
    for r in rules_to_add:
        new_kwargs, err = rule_config_kwargs_executable(dict(r.kwargs or {}), r.expectation)
        if err:
            skipped.append(f"{r.rule_id}: {err}")
            continue
        sanitized_rules.append(r.model_copy(update={"kwargs": new_kwargs}))
    if skipped:
        logger.warning("Batch rules skipped (not GX-executable): %s", "; ".join(skipped[:5]))
    rules_to_add = sanitized_rules
    if not rules_to_add:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "No rules in batch were GX-executable after sanitization.",
                "skipped": skipped[:20],
            },
        )

    # Set owner for each rule
    for r in rules_to_add:
        r.created_by = current_user.username

    from app.services.rule_identity_service import collect_all_rule_ids_in_env, prepare_rules_for_create

    id_pool = collect_all_rule_ids_in_env(env)
    rules_to_add = prepare_rules_for_create(rules_to_add, source="manual", existing_ids=id_pool)

    if not item or not isinstance(item.get("config_json"), dict):
        # No config yet: create minimal config with these rules
        cfg = TableConfig(
            table_name=table_name,
            datasource=datasource,
            execution_engine=ExecutionEngine.sql,
            connection_id=cid, # Use resolved cid
            rules=rules_to_add,
        )
        try:
            get_config_store().upsert_table_config(env, datasource.value, table_name, cfg.model_dump(mode="json"))
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail={"message": "Failed to create table config.", "error": str(e)},
            )
        return {"status": "success", "count": len(rules_to_add)}

    try:
        cfg = validate_table_config(item["config_json"])
    except ValueError as e:
        raise HTTPException(status_code=422, detail=_clean_schema_error(str(e)))

    existing_ids = collect_all_rule_ids_in_env(env)
    rules_to_add = prepare_rules_for_create(rules_to_add, source="manual", existing_ids=existing_ids)
    for r in rules_to_add:
        if r.rule_id in {x.rule_id for x in cfg.rules}:
            raise HTTPException(status_code=409, detail=f"rule_id '{r.rule_id}' already exists.")

    for rule in rules_to_add:
        cfg = upsert_rule(cfg, rule)

    try:
        get_config_store().upsert_table_config(env, datasource.value, table_name, cfg.model_dump(mode="json"))
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})

    return {"status": "success", "count": len(rules_to_add)}


@router.post("/{datasource}/{table_name}/rules")
def add_rule(
    datasource: DatasourceType, 
    table_name: str, 
    rule: RuleConfig,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    connection_id = _normalize_connection_id(connection_id)
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="CREATE_RULE",
        resource_type="DQ_RULE",
        resource_id=rule.rule_id,
        details={"table": table_name, "datasource": datasource.value}
    )
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)

    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        # Resolve connection_id for authorization check
        cid = connection_id
        if not cid and item and isinstance(item.get("config_json"), dict):
            cid = item["config_json"].get("connection_id")
        
        # If still None, try dynamic resolution
        if not cid:
            cid = _resolve_connection_id_dynamically(datasource, table_name, None)

        connection_name = None
        if cid:
            conn = get_connections_store().get_connection(datasource.value, cid)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user, datasource.value, cid, connection_name, table_name
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )


    # Set owner & initial version/audit fields
    rule.created_by = current_user.username
    rule.version = max(1, int(getattr(rule, "version", 1) or 1))
    rule.updated_at = datetime.now(timezone.utc).isoformat()
    rule.updated_by = current_user.username

    from app.services.rule_identity_service import assign_rule_identity, collect_all_rule_ids_in_env

    # Re-fetch item with fallback (connection_id mismatch protection)
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)

    if not item or not isinstance(item.get("config_json"), dict):
        # No config yet (e.g. table only discovered via API): create minimal config with this rule
        id_pool = collect_all_rule_ids_in_env(env)
        rule = assign_rule_identity(rule, source="manual", existing_ids=id_pool, is_new=True)
        cfg = TableConfig(
            table_name=table_name,
            datasource=datasource,
            execution_engine=ExecutionEngine.sql,
            connection_id=connection_id,
            rules=[rule],
        )
        try:
            get_config_store().upsert_table_config(env, datasource.value, table_name, cfg.model_dump(mode="json"))
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail={"message": "Failed to create table config.", "error": str(e)},
            )
        return {"status": "success", "rule": rule.model_dump(mode="json")}

    cfg = validate_table_config(item["config_json"])

    existing_ids = collect_all_rule_ids_in_env(env)
    rule = assign_rule_identity(rule, source="manual", existing_ids=existing_ids, is_new=True)

    if any(r.rule_id == rule.rule_id for r in cfg.rules):
        raise HTTPException(status_code=409, detail=f"rule_id '{rule.rule_id}' already exists.")

    new_cfg = upsert_rule(cfg, rule)
    if connection_id:
        new_cfg.connection_id = connection_id
        
    try:
        get_config_store().upsert_table_config(env, datasource.value, table_name, new_cfg.model_dump(mode="json"))
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})
    return {"status": "success", "rule": rule.model_dump(mode="json")}


@router.put("/{datasource}/{table_name}/rules/{rule_id}")
def update_rule(
    datasource: DatasourceType, 
    table_name: str, 
    rule_id: str, 
    rule: RuleConfig,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    connection_id = _normalize_connection_id(connection_id)
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="UPDATE_RULE",
        resource_type="DQ_RULE",
        resource_id=rule_id,
        details={"table": table_name, "datasource": datasource.value}
    )
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    # Fallback: try without connection_id if not found (handles mismatch)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")
    cfg = validate_table_config(item["config_json"])

    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    # Mutation: only owner/supervisor/super-admin may change an existing rule
    orig = next((r for r in cfg.rules if r.rule_id == rule_id), None)
    if not RbacScopeService.is_super_admin(current_user):
        if orig and not RbacScopeService.dq_rule_mutation_allowed(current_user, orig.created_by):
            raise HTTPException(
                status_code=403,
                detail="Permission denied: you cannot modify this rule.",
            )

    # Preserve original author for shared table governance metadata; track modifier
    if orig and orig.created_by:
        rule.created_by = orig.created_by
    elif not rule.created_by:
        rule.created_by = current_user.username
    rule.updated_by = current_user.username

    try:
        new_cfg = replace_rule(cfg, rule_id, rule)
        if connection_id:
            new_cfg.connection_id = connection_id
        updated_rule = next((r for r in new_cfg.rules if r.rule_id == rule_id), rule)

        get_config_store().upsert_table_config(
            env,
            datasource.value,
            table_name,
            new_cfg.model_dump(mode="json"),
            rule_ids_to_sync=[rule_id],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})
    return {"status": "success", "rule": updated_rule.model_dump(mode="json")}


@router.patch("/{datasource}/{table_name}/rules/{rule_id}/toggle")
def toggle_rule_enabled(
    datasource: DatasourceType, 
    table_name: str, 
    rule_id: str, 
    body: ToggleRequest,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    connection_id = _normalize_connection_id(connection_id)
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="TOGGLE_RULE",
        resource_type="DQ_RULE",
        resource_id=rule_id,
        details={"enabled": body.enabled, "table": table_name}
    )
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")
    cfg = validate_table_config(item["config_json"])

    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    if not RbacScopeService.is_super_admin(current_user):
        orig = next((r for r in cfg.rules if r.rule_id == rule_id), None)
        if orig and not RbacScopeService.dq_rule_mutation_allowed(current_user, orig.created_by):
            raise HTTPException(
                status_code=403,
                detail="Permission denied: you cannot modify this rule.",
            )

    try:
        new_cfg = toggle_rule(cfg, rule_id, body.enabled)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        get_config_store().upsert_table_config(
            env,
            datasource.value,
            table_name,
            new_cfg.model_dump(mode="json"),
            rule_ids_to_sync=[rule_id],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})
    toggled = next((r for r in new_cfg.rules if r.rule_id == rule_id), None)
    return {
        "status": "success",
        "rule_id": rule_id,
        "enabled": body.enabled,
        "version": toggled.version if toggled else None,
    }


@router.patch("/{datasource}/{table_name}/rules/{rule_id}/lifecycle")
def set_rule_lifecycle_status(
    datasource: DatasourceType,
    table_name: str,
    rule_id: str,
    body: LifecycleRequest,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Update a rule's lifecycle status (DRAFT, ACTIVE, DISABLED, DEPRECATED) and bump its version."""
    connection_id = _normalize_connection_id(connection_id)
    from app.services.audit_service import audit_service

    audit_service.log_config_change(
        user=current_user,
        action="UPDATE_RULE_LIFECYCLE",
        resource_type="DQ_RULE",
        resource_id=rule_id,
        details={"lifecycle_status": body.lifecycle_status, "table": table_name},
    )
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")
    cfg = validate_table_config(item["config_json"])

    if not RbacScopeService.is_super_admin(current_user):
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None
        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account.",
            )
        orig = next((r for r in cfg.rules if r.rule_id == rule_id), None)
        if orig and not RbacScopeService.dq_rule_mutation_allowed(current_user, orig.created_by):
            raise HTTPException(
                status_code=403,
                detail="Permission denied: you cannot modify this rule.",
            )

    try:
        new_cfg = set_rule_lifecycle(
            cfg,
            rule_id,
            body.lifecycle_status,
            updated_by=current_user.username,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        get_config_store().upsert_table_config(
            env,
            datasource.value,
            table_name,
            new_cfg.model_dump(mode="json"),
            rule_ids_to_sync=[rule_id],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})
    updated = next((r for r in new_cfg.rules if r.rule_id == rule_id), None)
    return {
        "status": "success",
        "rule": updated.model_dump(mode="json") if updated else None,
        "rule_id": rule_id,
        "lifecycle_status": body.lifecycle_status,
        "version": updated.version if updated else None,
    }


@router.delete("/{datasource}/{table_name}/rules/{rule_id}")
def remove_rule(
    datasource: DatasourceType, 
    table_name: str, 
    rule_id: str,
    connection_id: str | None = Query(None),
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    connection_id = _normalize_connection_id(connection_id)
    from app.services.audit_service import audit_service
    audit_service.log_config_change(
        user=current_user,
        action="DELETE_RULE",
        resource_type="DQ_RULE",
        resource_id=rule_id,
        details={"table": table_name}
    )
    env = get_settings().environment.value
    item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=connection_id)
    if not item or not isinstance(item.get("config_json"), dict):
        item = get_config_store().get_table_config(env, datasource.value, table_name, connection_id=None)
    if not item or not isinstance(item.get("config_json"), dict):
        raise HTTPException(status_code=404, detail="Config not found.")
    cfg = validate_table_config(item["config_json"])

    # Scope isolation: Check if user is allowed to access this table/datasource
    if not RbacScopeService.is_super_admin(current_user):
        from app.services.platform.store_factory import get_connections_store
        
        connection_name = None
        if cfg.connection_id:
            conn = get_connections_store().get_connection(datasource.value, cfg.connection_id)
            connection_name = conn.get("connection_name") if conn else None

        if not RbacScopeService.table_allowed(
            current_user,
            datasource.value,
            cfg.connection_id,
            connection_name,
            table_name,
        ):
            raise HTTPException(
                status_code=403,
                detail=f"Access to {datasource.value} table '{table_name}' is not allowed for your account."
            )

    if not RbacScopeService.is_super_admin(current_user):
        orig = next((r for r in cfg.rules if r.rule_id == rule_id), None)
        if orig and not RbacScopeService.dq_rule_mutation_allowed(current_user, orig.created_by):
            raise HTTPException(
                status_code=403,
                detail="Permission denied: you cannot modify this rule.",
            )

    try:
        new_cfg = delete_rule(cfg, rule_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        get_config_store().upsert_table_config(env, datasource.value, table_name, new_cfg.model_dump(mode="json"))
    except Exception as e:
        raise HTTPException(status_code=500, detail={"message": "Failed to store updated config.", "error": str(e)})
    return {"status": "success", "rule_id": rule_id}


# ---------------------------------------------------------------------------
# SQL Autocomplete for Custom SQL / Query-Based Rules
# ---------------------------------------------------------------------------

# In-memory cache for autocomplete data (tables and columns)
_autocomplete_cache: dict[str, dict[str, Any]] = {}
_autocomplete_cache_ttl = 300  # 5 minutes


def _get_cached_autocomplete(datasource: str, key: str) -> Any | None:
    """Get cached autocomplete data if not expired."""
    import time
    cache_key = f"{datasource}:{key}"
    if cache_key in _autocomplete_cache:
        entry = _autocomplete_cache[cache_key]
        if time.time() - entry["ts"] < _autocomplete_cache_ttl:
            return entry["data"]
    return None


def _set_cached_autocomplete(datasource: str, key: str, data: Any) -> None:
    """Set autocomplete data in cache."""
    import time
    cache_key = f"{datasource}:{key}"
    _autocomplete_cache[cache_key] = {"data": data, "ts": time.time()}


@router.get("/{datasource}/autocomplete/catalogs")
def autocomplete_catalogs(
    datasource: DatasourceType,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    prefix: str = Query(default="", description="Prefix to filter catalogs"),
    limit: int = Query(default=50, ge=1, le=200, description="Max results to return"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get catalog/database suggestions for SQL autocomplete.
    Requires connection_id to be provided.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    # Check cache first
    cached = _get_cached_autocomplete(datasource.value, "catalogs")
    if cached is not None:
        all_catalogs = cached
    else:
        from app.services.platform.store_factory import get_secret_store
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        if not creds:
            return {"datasource": datasource.value, "suggestions": [], "error": f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."}
        
        all_catalogs: list[str] = []
        
        try:
            if datasource == DatasourceType.databricks:
                from app.services.databricks_api import discover_tables_via_api
                result = {"tables": discover_tables_via_api(creds)}
                logger.info(f"Databricks discovery returned {len(result.get('tables', []))} tables")
                # Extract unique catalogs/databases - Databricks uses "catalog" key
                catalogs_set = set()
                for t in result.get("tables", []):
                    # Databricks returns "catalog", fallback to "database"
                    db = t.get("catalog") or t.get("database", "")
                    if db:
                        catalogs_set.add(db)
                all_catalogs = sorted(catalogs_set)
                logger.info(f"Found {len(all_catalogs)} unique catalogs: {all_catalogs[:5]}")
            elif datasource == DatasourceType.snowflake:
                discovery_result = _discover_snowflake_tables(creds, connection_id)
                catalogs_set = set()
                for t in discovery_result.get("tables", []):
                    db = t.get("database", "")
                    if db:
                        catalogs_set.add(db)
                all_catalogs = sorted(catalogs_set)
            elif datasource == DatasourceType.bigquery:
                # For BigQuery, catalogs are projects.
                project = creds.get("project_id")
                if project:
                    all_catalogs = [project]
            
            _set_cached_autocomplete(datasource.value, "catalogs", all_catalogs)
            
        except Exception as e:
            logger.warning(f"Failed to fetch catalogs for autocomplete: {e}")
            return {"datasource": datasource.value, "suggestions": [], "error": str(e)}
    
    # Filter by prefix
    prefix_lower = prefix.lower()
    filtered = []
    for cat in all_catalogs:
        if prefix_lower == "" or cat.lower().startswith(prefix_lower):
            filtered.append({
                "type": "catalog",
                "name": cat,
                "display": cat,
            })
            if len(filtered) >= limit:
                break
    
    return {"datasource": datasource.value, "prefix": prefix, "suggestions": filtered}


@router.get("/{datasource}/autocomplete/schemas")
def autocomplete_schemas(
    datasource: DatasourceType,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    catalog: str = Query(..., description="Catalog/database to get schemas for"),
    prefix: str = Query(default="", description="Prefix to filter schemas"),
    limit: int = Query(default=50, ge=1, le=200, description="Max results to return"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get schema suggestions for a specific catalog.
    Requires connection_id to be provided.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    cache_key = f"schemas:{catalog}"
    cached = _get_cached_autocomplete(datasource.value, cache_key)
    if cached is not None:
        all_schemas = cached
    else:
        from app.services.platform.store_factory import get_secret_store
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        if not creds:
            return {"datasource": datasource.value, "suggestions": [], "error": f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."}
        
        all_schemas: list[str] = []
        
        try:
            if datasource == DatasourceType.databricks:
                from app.services.databricks_api import discover_tables_via_api
                result = {"tables": discover_tables_via_api(creds)}
                logger.info(f"Looking for schemas in catalog '{catalog}' from {len(result.get('tables', []))} tables")
                schemas_set = set()
                for t in result.get("tables", []):
                    # Databricks uses "catalog" key
                    t_catalog = t.get("catalog") or t.get("database", "")
                    if t_catalog.lower() == catalog.lower():
                        schema = t.get("schema", "")
                        if schema:
                            schemas_set.add(schema)
                all_schemas = sorted(schemas_set)
                logger.info(f"Found {len(all_schemas)} schemas: {all_schemas[:10]}")
            elif datasource == DatasourceType.snowflake:
                discovery_result = _discover_snowflake_tables(creds, connection_id)
                schemas_set = set()
                for t in discovery_result.get("tables", []):
                    if t.get("database", "").lower() == catalog.lower():
                        schema = t.get("schema", "")
                        if schema:
                            schemas_set.add(schema)
                all_schemas = sorted(schemas_set)
            elif datasource == DatasourceType.bigquery:
                # For BigQuery, discovering schemas (datasets) for a project
                discovery_result = _discover_bigquery_tables(creds, None, project_id=catalog)
                schemas_set = set()
                for t in discovery_result.get("tables", []):
                    # BigQuery table_name: project.dataset.table
                    parts = t.get("table_name", "").split(".")
                    if len(parts) >= 2:
                        schema = parts[-2]
                        if schema:
                            schemas_set.add(schema)
                all_schemas = sorted(schemas_set)
            
            _set_cached_autocomplete(datasource.value, cache_key, all_schemas)
            
        except Exception as e:
            logger.warning(f"Failed to fetch schemas for autocomplete: {e}")
            return {"datasource": datasource.value, "suggestions": [], "error": str(e)}
    
    prefix_lower = prefix.lower()
    filtered = []
    for schema in all_schemas:
        if prefix_lower == "" or schema.lower().startswith(prefix_lower):
            filtered.append({
                "type": "schema",
                "name": schema,
                "display": schema,
                "catalog": catalog,
            })
            if len(filtered) >= limit:
                break
    
    return {"datasource": datasource.value, "catalog": catalog, "prefix": prefix, "suggestions": filtered}


@router.get("/{datasource}/autocomplete/tables")
def autocomplete_tables(
    datasource: DatasourceType,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    catalog: str = Query(default="", description="Catalog to filter by"),
    schema: str = Query(default="", description="Schema to filter by"),
    prefix: str = Query(default="", description="Prefix to filter tables"),
    limit: int = Query(default=50, ge=1, le=200, description="Max results to return"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get table suggestions for SQL autocomplete.
    Returns tables matching the prefix for the given datasource.
    Can filter by catalog and schema for hierarchical navigation.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    # Check cache first
    cache_key = f"tables:{catalog}:{schema}" if (catalog or schema) else "tables"
    cached = _get_cached_autocomplete(datasource.value, cache_key)
    if cached is not None:
        all_tables = cached
    else:
        # Load credentials and fetch tables
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        if not creds:
            return {"datasource": datasource.value, "suggestions": [], "error": "Credentials not configured"}
        
        all_tables: list[dict[str, str]] = []
        
        try:
            if datasource == DatasourceType.databricks:
                # Use databricks_api for table discovery
                from app.services.databricks_api import discover_tables_via_api
                result = {"tables": discover_tables_via_api(creds)}
                logger.info(f"Filtering tables by catalog='{catalog}', schema='{schema}' from {len(result.get('tables', []))} tables")
                # Convert to list of table info
                for t in result.get("tables", []):
                    table_name = t.get("table_name", "")
                    # Databricks uses "catalog" key
                    t_catalog = t.get("catalog") or t.get("database", "")
                    t_schema = t.get("schema", "")
                    
                    # Filter by catalog and schema if provided
                    if catalog and t_catalog.lower() != catalog.lower():
                        continue
                    if schema and t_schema.lower() != schema.lower():
                        continue
                    
                    # Extract just the table name (last part)
                    simple_name = table_name.split(".")[-1] if "." in table_name else table_name
                    
                    all_tables.append({
                        "name": simple_name,
                        "schema": t_schema,
                        "database": t_catalog,
                        "full_name": table_name,
                    })
                logger.info(f"Found {len(all_tables)} matching tables")
            elif datasource == DatasourceType.snowflake:
                # Discover snowflake tables
                discovery_result = _discover_snowflake_tables(creds, connection_id)
                for t in discovery_result.get("tables", []):
                    table_name = t.get("table_name", "")
                    t_catalog = t.get("database", "")
                    t_schema = t.get("schema", "")
                    
                    if catalog and t_catalog.lower() != catalog.lower():
                        continue
                    if schema and t_schema.lower() != schema.lower():
                        continue
                    
                    simple_name = table_name.split(".")[-1] if "." in table_name else table_name
                    
                    all_tables.append({
                        "name": simple_name,
                        "schema": t_schema,
                        "database": t_catalog,
                        "full_name": table_name,
                    })
            elif datasource == DatasourceType.bigquery:
                # Discover BigQuery tables for the project/dataset
                discovery_result = _discover_bigquery_tables(creds, schema_filter=schema, project_id=catalog)
                for t in discovery_result.get("tables", []):
                    table_name = t.get("table_name", "")
                    # BigQuery table_name: project.dataset.table
                    parts = table_name.split(".")
                    t_catalog = parts[0] if len(parts) >= 3 else catalog
                    t_schema = parts[-2] if len(parts) >= 2 else schema
                    simple_name = parts[-1]
                    
                    all_tables.append({
                        "name": simple_name,
                        "schema": t_schema,
                        "database": t_catalog,
                        "full_name": table_name,
                    })
            
            # Cache the results
            _set_cached_autocomplete(datasource.value, cache_key, all_tables)
            
        except Exception as e:
            logger.warning(f"Failed to fetch tables for autocomplete: {e}")
            return {"datasource": datasource.value, "suggestions": [], "error": str(e)}
    
    # Filter by prefix (case-insensitive)
    prefix_lower = prefix.lower()
    filtered = []
    for t in all_tables:
        name = t.get("name", "") or t.get("full_name", "")
        if prefix_lower == "" or name.lower().startswith(prefix_lower):
            filtered.append({
                "type": "table",
                "name": name,
                "schema": t.get("schema", ""),
                "database": t.get("database", ""),
                "display": name,
            })
            if len(filtered) >= limit:
                break
    
    return {
        "datasource": datasource.value,
        "catalog": catalog,
        "schema": schema,
        "prefix": prefix,
        "suggestions": filtered,
        "total_tables": len(all_tables),
    }


@router.get("/{datasource}/autocomplete/columns")
def autocomplete_columns(
    datasource: DatasourceType,
    connection_id: str = Query(..., description="Integration connection ID (required). Configure in Integrations tab."),
    table: str = Query(..., description="Table name to get columns for"),
    prefix: str = Query(default="", description="Prefix to filter columns"),
    limit: int = Query(default=100, ge=1, le=500, description="Max results to return"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get column suggestions for SQL autocomplete.
    Returns columns matching the prefix for the given table.
    Requires connection_id to be provided.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    # Check cache first
    cache_key = f"columns:{table}"
    cached = _get_cached_autocomplete(datasource.value, cache_key)
    if cached is not None:
        all_columns = cached
    else:
        # Load credentials and fetch columns
        from app.services.platform.store_factory import get_secret_store
        creds = get_secret_store().load_secret(datasource.value, connection_id)
        if not creds:
            return {"datasource": datasource.value, "table": table, "suggestions": [], "error": f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."}
        
        all_columns: list[dict[str, str]] = []
        
        try:
            # Use existing column discovery logic
            cols_result = list_table_columns(datasource, table, connection_id=connection_id)
            for col_name in cols_result.get("columns", []):
                all_columns.append({
                    "name": col_name,
                    "type": "column",
                })
            
            # Cache the results
            _set_cached_autocomplete(datasource.value, cache_key, all_columns)
            
        except Exception as e:
            logger.warning(f"Failed to fetch columns for autocomplete: {e}")
            return {"datasource": datasource.value, "table": table, "suggestions": [], "error": str(e)}
    
    # Filter by prefix (case-insensitive)
    prefix_lower = prefix.lower()
    filtered = []
    for c in all_columns:
        name = c.get("name", "")
        if prefix_lower == "" or prefix_lower in name.lower():
            filtered.append({
                "type": "column",
                "name": name,
                "display": name,
                "table": table,
            })
            if len(filtered) >= limit:
                break
    
    return {
        "datasource": datasource.value,
        "table": table,
        "prefix": prefix,
        "suggestions": filtered,
        "total_columns": len(all_columns),
    }


@router.get("/{datasource}/autocomplete/all")
def autocomplete_all(
    datasource: DatasourceType,
    prefix: str = Query(default="", min_length=2, description="Prefix to search (min 2 chars)"),
    limit: int = Query(default=30, ge=1, le=100, description="Max results to return"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get combined table and column suggestions for SQL autocomplete.
    This is a convenience endpoint that searches both tables and columns.
    Requires at least 2 characters to search.
    """
    suggestions: list[dict[str, Any]] = []
    
    # Get table suggestions
    tables_result = autocomplete_tables(datasource, prefix, limit=limit // 2)
    for s in tables_result.get("suggestions", []):
        s["type"] = "table"
        suggestions.append(s)
    
    # Get SQL keywords that match prefix
    sql_keywords = [
        "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "IN", "LIKE", "BETWEEN",
        "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON", "AS", "ORDER", "BY",
        "GROUP", "HAVING", "LIMIT", "OFFSET", "UNION", "INSERT", "UPDATE", "DELETE",
        "CREATE", "DROP", "ALTER", "TABLE", "INDEX", "VIEW", "DISTINCT", "COUNT",
        "SUM", "AVG", "MIN", "MAX", "CASE", "WHEN", "THEN", "ELSE", "END", "NULL",
        "IS", "NOT", "EXISTS", "COALESCE", "CAST", "CONVERT", "DATE", "TIMESTAMP",
    ]
    
    prefix_upper = prefix.upper()
    for kw in sql_keywords:
        if kw.startswith(prefix_upper):
            suggestions.append({
                "type": "keyword",
                "name": kw,
                "display": kw,
            })
            if len(suggestions) >= limit:
                break
    
    return {
        "datasource": datasource.value,
        "prefix": prefix,
        "suggestions": suggestions[:limit],
    }


class RunSqlRequest(BaseModel):
    """Request body for running a SQL query."""
    model_config = ConfigDict(extra="forbid")
    
    sql: str = Field(..., min_length=1, max_length=10000, description="SQL query to execute")
    limit: int = Field(default=100, ge=1, le=1000, description="Max rows to return")
    connection_id: Optional[str] = Field(None, description="Integration connection ID (optional). Defaults to first active connection if missing.")


@router.post("/{datasource}/query/run")
def run_sql_query(
    datasource: DatasourceType,
    request: RunSqlRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Execute a SQL query and return results.
    If connection_id is not provided, defaults to the first available connection for the datasource.
    """
    connection_id = request.connection_id
    
    if not connection_id:
        # Resolve dynamically from extracted table names (Probing + Self-Healing)
        import re
        # Support hyphens for BigQuery project IDs
        table_matches = re.findall(r"(?:FROM|JOIN)\s+([a-zA-Z0-9_\.\-]+)", request.sql, re.IGNORECASE)
        
        for tn in table_matches:
            connection_id = _resolve_connection_id_dynamically(datasource, tn)
            if connection_id:
                logger.info(f"Resolved connection_id={connection_id} dynamically for {tn} in SQL")
                break
                
    if not connection_id:
        # Final global fallback: use the first available 'connected' integration for this datasource
        # (This handles the case where no known tables were detected in the SQL)
        connection_id = _resolve_connection_id_dynamically(datasource, "")

    if not connection_id:
        raise HTTPException(
            status_code=400,
            detail=f"No connection_id provided and no connection found for {datasource.value}. Please configure a connection in the Integrations tab."
        )

    # Scope Check
    if not RbacScopeService.is_super_admin(current_user):
        connection_name = None
        from app.services.platform.store_factory import get_connections_store
        conn = get_connections_store().get_connection(datasource.value, connection_id)
        connection_name = conn.get("connection_name") if conn else None
        
        # Note: run_sql_query is more permissive on table_name check because it supports arbitrary SQL,
        # but the resolved connection must at least be in the user's allowed list.
        if not RbacScopeService.platform_allowed(current_user, datasource.value, connection_id, connection_name):
            raise HTTPException(status_code=403, detail=f"You do not have permission to run queries on this {datasource.value} connection.")

    from app.services.audit_service import audit_service

    audit_service.log_action(
        current_user,
        "EXECUTE_SQL",
        "DATASOURCE",
        datasource.value,
        f"User executed SQL on {datasource.value}: {request.sql[:100]}...",
    )

    creds = get_secret_store().load_secret(datasource.value, connection_id)
    if not creds:
        raise HTTPException(
            status_code=400,
            detail=f"No credentials found for connection_id={connection_id}. Save credentials in the Integrations tab first."
        )
    
    sql = request.sql.strip()
    limit = request.limit
    
    # Basic SQL injection prevention - only allow SELECT queries
    sql_upper = sql.upper().strip()
    if not sql_upper.startswith("SELECT"):
        raise HTTPException(
            status_code=400,
            detail="Only SELECT queries are allowed for testing. Query must start with SELECT."
        )
    
    # Check for dangerous keywords
    dangerous_keywords = ["DROP", "DELETE", "TRUNCATE", "ALTER", "INSERT", "UPDATE", "CREATE", "GRANT", "REVOKE"]
    for kw in dangerous_keywords:
        # Check if keyword appears as a word (not part of another word)
        if f" {kw} " in f" {sql_upper} " or sql_upper.startswith(f"{kw} "):
            raise HTTPException(
                status_code=400,
                detail=f"Query contains disallowed keyword: {kw}. Only SELECT queries are allowed."
            )
    
    from app.services.sql_query_run import apply_preview_row_limit

    sql = apply_preview_row_limit(sql, limit)
    
    try:
        if datasource == DatasourceType.databricks:
            result = _execute_databricks_query(creds, sql, limit)
        elif datasource == DatasourceType.snowflake:
            result = _execute_snowflake_query(creds, sql, limit)
        elif datasource == DatasourceType.bigquery:
            result = _execute_bigquery_query(creds, sql, limit)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported datasource: {datasource.value}")
        
        return {
            "success": True,
            "datasource": datasource.value,
            "columns": result["columns"],
            "rows": result["rows"],
            "row_count": len(result["rows"]),
            "truncated": result.get("truncated", False),
            "executed_sql": sql,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"SQL query execution failed: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Query execution failed: {str(e)}"
        )


def _execute_databricks_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against Databricks and return results."""
    try:
        from databricks import sql as dbsql  # type: ignore
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="Databricks SQL connector not installed. Install with: pip install databricks-sql-connector"
        )
    
    # Normalize credentials
    from app.services.integrations.databricks import normalize_databricks_payload
    p = normalize_databricks_payload(creds)
    
    required = ["server_hostname", "http_path", "access_token"]
    missing = [k for k in required if not p.get(k)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required Databricks credentials: {', '.join(missing)}"
        )
    
    # Validate that all required fields are non-empty strings (connector fails with None/empty)
    server_hostname = p.get("server_hostname", "").strip() if p.get("server_hostname") else ""
    http_path = p.get("http_path", "").strip() if p.get("http_path") else ""
    access_token = p.get("access_token", "").strip() if p.get("access_token") else ""

    if not server_hostname or not http_path or not access_token:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Databricks credentials must be non-empty strings. "
                f"server_hostname={'present' if server_hostname else 'missing'}, "
                f"http_path={'present' if http_path else 'missing'}, "
                f"access_token={'present' if access_token else 'missing'}"
            )
        )
    
    try:
        conn = dbsql.connect(
            server_hostname=server_hostname,
            http_path=http_path,
            access_token=access_token,
        )
        if conn is None:
            raise HTTPException(
                status_code=500,
                detail="Databricks connection object is None after connect(). Check credentials."
            )
    except AttributeError as e:
        if "'NoneType' object has no attribute 'request'" in str(e) or "request" in str(e):
            logger.error(
                f"Databricks connection HTTP client not initialized. "
                f"Check credentials: server_hostname={'present' if server_hostname else 'missing'}, "
                f"http_path={'present' if http_path else 'missing'}, "
                f"access_token={'present' if access_token else 'missing'}"
            )
            raise HTTPException(
                status_code=500,
                detail=(
                    "Databricks connection failed: HTTP client not initialized. "
                    "Please verify your Databricks credentials (host, http_path, access_token) are correct "
                    "and the connection endpoint is accessible."
                )
            ) from e
        raise
    except Exception as e:
        logger.error(f"Databricks connection failed: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Databricks connection failed: {str(e)}"
        ) from e

    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)
                
                # Get column names
                columns = []
                if cursor.description:
                    columns = [desc[0] for desc in cursor.description]
                
                # Fetch rows
                rows = cursor.fetchmany(limit + 1)  # Fetch one extra to detect truncation
                truncated = len(rows) > limit
                if truncated:
                    rows = rows[:limit]
                
                # Convert to list of lists (JSON-serializable)
                rows_data = []
                for row in rows:
                    row_data = []
                    for val in row:
                        # Convert non-serializable types to strings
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
        logger.error(f"Databricks query execution error: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Databricks query failed: {str(e)}"
        )


def _execute_snowflake_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against Snowflake and return results."""
    try:
        import snowflake.connector  # type: ignore
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="Snowflake connector not installed. Install with: pip install snowflake-connector-python"
        )
    
    required = ["account", "user", "password"]
    missing = [k for k in required if not creds.get(k)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required Snowflake credentials: {', '.join(missing)}"
        )
    
    try:
        conn_params = {
            "account": creds["account"],
            "user": creds["user"],
            "password": creds["password"],
        }
        
        # Optional parameters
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
                
                # Get column names
                columns = []
                if cursor.description:
                    columns = [desc[0] for desc in cursor.description]
                
                # Fetch rows
                rows = cursor.fetchmany(limit + 1)
                truncated = len(rows) > limit
                if truncated:
                    rows = rows[:limit]
                
                # Convert to list of lists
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
        logger.error(f"Snowflake query execution error: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Snowflake query failed: {str(e)}"
        )


def _execute_bigquery_query(creds: dict[str, Any], sql: str, limit: int) -> dict[str, Any]:
    """Execute a query against BigQuery and return results."""
    try:
        from google.cloud import bigquery
        from google.oauth2 import service_account
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="Google Cloud BigQuery library not installed. Install with: pip install google-cloud-bigquery"
        )
    
    # Normalize credentials
    from app.services.integrations.bigquery import normalize_bigquery_payload
    p = normalize_bigquery_payload(creds)
    
    project_id = p.get("project_id")
    if not project_id:
        raise HTTPException(
            status_code=400,
            detail="Missing required BigQuery project_id."
        )
    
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
            maximum_bytes_billed=10**9, # 1GB safety limit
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
        raise HTTPException(
            status_code=500,
            detail=f"BigQuery query failed: {str(e)}"
        )

@router.get("/{datasource}/{table_name}/stats/latest")
def get_table_stats_endpoint(
    datasource: str,
    table_name: str,
    current_user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """
    Returns rule execution statistics for the latest run of a table.
    - Status counts: passed, failed, skipped
    - Last run timestamp
    Used by Lineage/Drilldown drilldown components.
    """
    from app.services.results_store import get_latest_table_stats
    
    # Scope Check
    if not RbacScopeService.is_super_admin(current_user):
        if not RbacScopeService.table_allowed(current_user, datasource, None, None, table_name):
            raise HTTPException(status_code=403, detail=f"Access to stats for '{table_name}' is forbidden.")

    try:
        return get_latest_table_stats(datasource, table_name)
    except Exception as e:
        logger.error(f"Failed to fetch latest stats for {table_name}: {e}")
        return {
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "last_run": None,
            "error": str(e)
        }
