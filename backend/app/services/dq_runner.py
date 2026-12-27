from __future__ import annotations

import concurrent.futures
import logging
import re
import time
import traceback
import warnings
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Any, Iterable
from uuid import uuid4

from app.core.config import get_settings
from app.domain.models import DatasourceType, RuleConfig, TableConfig
from app.domain.schemas import ExecutionRequest, RuleResult, RunMode, TableRunResult
from app.services.config_store import load_table_config
from app.services.execution.engine_factory import EngineWiringError, create_execution_engine
from app.services.results.rule_results_store import RuleExecutionResult
from app.services.platform.store_factory import get_results_store
from app.services.persistence.bundle import ExecutionBundle, ExecutionInfo, FailedSampleBatch
from app.services.persistence.metadata import persist_rule_metadata
from app.services.persistence.writer import PersistenceWriter, flush_deferred_bundle, legacy_deferred_to_bundle
from app.services.scoring.dq_scoring import (
    compute_pass_ratio,
    compute_rule_score,
    score_table_run,
)
from app.domain.history_models import RuleRunHistoryEntry, HistoryStatus, LaunchType
from app.services.rule_result_presentation import (
    build_result_presentation,
    extract_counts,
)
from app.services.execution.run_metrics import (
    ExecutionMetricsCollector,
    bind_metrics_collector,
    build_execution_performance_summary,
    get_metrics_collector,
    reset_metrics_collector,
)
from app.services.execution.rule_router import (
    ExecutionRoute,
    TableSparkRoutingDecision,
    resolve_execution_route,
    resolve_table_spark_routing,
    routing_debug_info,
    should_fallback_to_sql,
)
from app.services.execution.spark_run_context import SparkRunContext
from app.services.execution.spark_rule_executor import SparkRuleExecutionResult, execute_spark_rule
from app.services.execution.fault_tolerance import (
    enrich_execution_performance_summary,
    is_system_level_failure,
    safe_spark_timings,
)

from app.services.execution.extended_sql_checks import (
    EXTENDED_NATIVE_SQL_EXPECTATIONS,
    execute_extended_native_sql,
)

logger = logging.getLogger(__name__)
_SUPPORTED_NATIVE_SQL_EXPECTATIONS = {
    "expect_column_values_to_be_null",
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_be_in_type_list",
    "expect_column_to_exist",
    "expect_column_min_to_be_between",
    "expect_column_max_to_be_between",
    *EXTENDED_NATIVE_SQL_EXPECTATIONS,
}

# Global executor for rule-level "best-effort" timeouts.
# This avoids the overhead of creating/destroying an executor for every single rule.
_RULE_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=20, thread_name_prefix="dq_rule_runner")


DEFAULT_RULE_TIMEOUT_SECONDS = 600


def _record_warehouse_sql_execute(count: int = 1) -> None:
    metrics = get_metrics_collector()
    if metrics is not None:
        metrics.increment_sql_execute(count)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except Exception:
        return None


def _extract_counts(
    details: dict[str, Any],
    expectation: str | None = None,
) -> tuple[int | None, int | None]:
    """Extract (unexpected_count, total_count) from a GE result-like structure."""
    return extract_counts(details, expectation)


def _enrich_outcome_with_presentation(
    rule: RuleConfig,
    outcome: _RuleExecutionOutcome,
) -> _RuleExecutionOutcome:
    """Attach human-readable metrics/explanation; fix counts for non-row-level rules."""
    details = dict(outcome.details or {})
    expectation = rule.expectation
    unexpected_count, total_count = extract_counts(details, expectation)
    presentation = build_result_presentation(
        expectation=expectation,
        status=outcome.status,
        kwargs=rule.kwargs,
        details=details,
        unexpected_count=unexpected_count,
        total_count=total_count,
        column=rule.column,
        columns=rule.columns,
        error_message=details.get("error") if outcome.status == "ERROR" else None,
    )
    details["result_presentation"] = presentation
    details["explanation"] = presentation["explanation"]
    if unexpected_count is not None:
        details["unexpected_count"] = unexpected_count
    if total_count is not None:
        details["element_count"] = total_count
    return _RuleExecutionOutcome(
        status=outcome.status,
        details=details,
        unexpected_count=unexpected_count,
        total_count=total_count,
        actual_value=outcome.actual_value,
    )


def _extract_actual_value(details: dict[str, Any]) -> dict[str, Any] | None:
    """
    Extract actual/observed value from GE result for storage.
    Covers all expectation types: observed_value, missing_columns (expect_column_to_exist),
    unexpected_list, element_count, etc., so Failed samples can show actual for every rule.
    """
    result = details.get("result")
    if not isinstance(result, dict):
        return None
    out: dict[str, Any] = {}
    if "observed_value" in result:
        v = result["observed_value"]
        if isinstance(v, (list, dict)):
            out["observed_value"] = v
        else:
            out["observed_value"] = v
    if "unexpected_count" in result:
        out["unexpected_count"] = result["unexpected_count"]
    if "element_count" in result:
        out["element_count"] = result["element_count"]
    # expect_column_to_exist and similar: missing_columns when column is absent
    if "missing_columns" in result:
        out["missing_columns"] = result["missing_columns"]
    # Partial/unexpected lists (cap size for storage)
    for key in ("unexpected_list", "partial_unexpected_list"):
        if key in result and isinstance(result[key], list):
            out[key] = result[key][:100]
    # If nothing captured yet, store a minimal copy of result so UI can show something
    if not out and result:
        for k in ("missing_columns", "observed_value", "unexpected_count", "element_count", "details"):
            if k in result:
                val = result[k]
                if isinstance(val, list) and len(val) > 100:
                    out[k] = val[:100]
                else:
                    out[k] = val
    return out if out else None


def _extract_unexpected_rows(details: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
    """
    Extract sample failed/unexpected rows from GE result if available.
    GE may provide partial_unexpected_list, unexpected_list, or unexpected_index_list.
    """
    result = details.get("result")
    if not isinstance(result, dict):
        return []
    rows: list[dict[str, Any]] = []
    # partial_unexpected_list: list of unexpected values (or dicts)
    partial = result.get("partial_unexpected_list") or result.get("unexpected_list")
    if isinstance(partial, list):
        for i, v in enumerate(partial[:limit]):
            if isinstance(v, dict):
                rows.append(v)
            else:
                rows.append({"value": v, "_idx": i})
    return rows


def _status_from_success(success: bool) -> str:
    return "PASS" if success else "FAIL"


def _generate_explanation(
    status: str,
    rows_checked: int | None,
    rows_failed: int | None,
    error_message: str | None = None,
    rule: RuleConfig | None = None,
    observed_value: str | None = None,
) -> str:
    """Generate a human-readable explanation for the rule run result."""
    if status == "PASS":
        if rows_checked is not None and rows_checked > 0:
            # Handle threshold-based pass (mostly)
            if rows_failed is not None and rows_failed > 0 and rule and rule.kwargs:
                mostly = rule.kwargs.get("mostly")
                if mostly is not None:
                    try:
                        mostly_val = float(mostly)
                        allowed_fail_pct = (1.0 - mostly_val) * 100.0
                        observed_fail_pct = (rows_failed / rows_checked) * 100.0
                        return (
                            f"Out of {rows_checked:,} rows, {rows_failed:,} rows failed the rule. "
                            f"However, the allowed failure threshold is {allowed_fail_pct:g}%, "
                            f"and the observed failure rate is {observed_fail_pct:.2f}% which is within this limit. "
                            f"Therefore, the rule is considered passed."
                        )
                    except (ValueError, TypeError):
                        pass

            # Standard pass with more context
            desc = ""
            if rule:
                exp = rule.expectation
                col = rule.column or (rule.columns[0] if rule.columns and len(rule.columns) > 0 else None)
                
                mapping = {
                    "expect_column_values_to_not_be_null": "no null values found",
                    "expect_column_values_to_be_null": "all values were null",
                    "expect_column_values_to_be_unique": "no duplicate values found",
                    "expect_column_values_to_be_between": "all values within expected range",
                    "expect_column_values_to_be_in_set": "all values within allowed set",
                    "expect_column_values_to_match_regex": "all values matched regex pattern",
                    "expect_column_values_to_match_like_pattern": "all values matched pattern",
                    "expect_table_row_count_to_be_between": "row count within expected range",
                    "expect_table_row_count_to_equal": "row count matched expected value",
                }
                
                detail = mapping.get(exp)
                if detail:
                    if col:
                        desc = f" ({detail} in {col})"
                    else:
                        desc = f" ({detail})"

            # Special handling for schema-level rules that don't have rows_checked
            if exp == "expect_column_to_exist":
                col_name = rule.column or "column"
                return f"Structural check PASSED: The required column '{col_name}' was found in the table schema."

            return f"Out of {rows_checked:,} rows, all rows passed the rule{desc}."
        
        # Schema/Table level pass with no counts
        if rule and rule.expectation == "expect_column_to_exist":
             col_name = rule.column or "column"
             return f"Structural check PASSED: The required column '{col_name}' was found in the table schema."
             
        return "Passed - the rule was satisfied."
    if status == "FAIL":
        if rule and rule.expectation in (
            "expect_column_values_to_be_of_type",
            "expect_column_values_to_be_in_type_list",
        ):
            col = rule.column or (rule.columns[0] if rule.columns else None)
            expected = rule.kwargs.get("type_") if rule.kwargs else None
            if rule.expectation == "expect_column_values_to_be_in_type_list":
                type_list = rule.kwargs.get("type_list") if rule.kwargs else None
                expected = ", ".join(str(t) for t in type_list) if isinstance(type_list, list) else expected
            if observed_value:
                return (
                    f"Failed — column {col!r} is {observed_value!r} in the catalog, "
                    f"but the rule expects {expected!r}. Update the Type field to match."
                )
            return (
                f"Failed — column {col!r} warehouse type does not match the rule "
                f"(expected {expected!r}). Update the Type field to match the catalog."
            )
        if rows_checked is not None and rows_failed is not None:
            col = rule.column or (rule.columns[0] if rule and rule.columns and len(rule.columns) > 0 else None)
            if col:
                return f"Failed - out of {rows_checked:,} rows, {rows_failed:,} rows failed the rule in column '{col}'."
            return f"Failed - out of {rows_checked:,} rows, {rows_failed:,} rows failed the rule."
        return f"Failed - some rows did not satisfy the rule."
    if status == "SKIPPED":
        return "Skipped - the specific job failed or was not executed in the warehouse, so the rule execution was skipped."
    if status == "ERROR":
        return f"Error - rule execution failed: {error_message or 'unknown error'}"
    return ""


def _run_with_timeout(fn, *, timeout_s: int) -> Any:
    """
    Best-effort timeout using a shared thread pool.
    """
    fut = _RULE_EXECUTOR.submit(fn)
    return fut.result(timeout=timeout_s)


@dataclass(frozen=True)
class _RuleExecutionOutcome:
    status: str  # PASS|FAIL|ERROR
    details: dict[str, Any]
    unexpected_count: int | None
    total_count: int | None
    actual_value: dict[str, Any] | None = None


class _ValidatorWrapper:
    """
    Simulates a Great Expectations dataset using a Modern GX Validator.
    This allows the rest of dq_runner (which expects dataset methods) to work 
    transparently with GX 1.x.
    """
    def __init__(self, validator: Any):
        self._validator = validator

    def get_table_columns(self) -> list[str]:
        """Best-effort column list for casing normalization (GX 1.x SQL batches)."""
        try:
            batch = getattr(self._validator, "active_batch", None)
            if batch is None:
                return []
            cols = getattr(batch, "columns", None)
            if callable(cols):
                return [str(c) for c in cols()]
            if cols is not None:
                return [str(c) for c in list(cols)]
        except Exception:
            pass
        return []

    @property
    def columns(self) -> list[str]:
        return self.get_table_columns()

    def __getattr__(self, name: str):
        # Forward expectation calls to the validator
        if name.startswith("expect_"):
            def wrapper(*args, **kwargs):
                # GX 1.x: Validator.validate_expectation(expectation_name, **kwargs)
                res = self._validator.validate_expectation(name, **kwargs)
                return _validator_result_to_dict(res)
            return wrapper
        return getattr(self._validator, name)


class _ValidatorResultMock:
    """
    Simulates a GE dataset when results have been pre-calculated (e.g. via Native SQL bridge).
    """
    def __init__(self, result_dict: dict[str, Any]):
        self._result = result_dict

    def __getattr__(self, name: str):
        if name.startswith("expect_"):
            # Return the pre-calculated result regardless of passed kwargs
            return lambda *args, **kwargs: self._result
        return getattr(self._result, name)


def _validator_result_to_dict(evr: Any) -> dict[str, Any]:
    """Convert a GE v1.x ValidationResult to a legacy dict."""
    if evr is None:
        return {"success": False, "result": {}, "exception": "GE result is None"}
    out: dict[str, Any] = {"success": bool(getattr(evr, "success", False))}
    # GE 1.x: evr.result is a dictionary-like object (ExpectationValidationResult)
    if hasattr(evr, "to_json_dict"):
        try:
            d = evr.to_json_dict()
            if "result" in d:
                out["result"] = d["result"]
            if "exception_info" in d:
                out["exception_info"] = d["exception_info"]
        except Exception:
            pass
    elif hasattr(evr, "result"):
        r = getattr(evr, "result", None)
        if r is not None:
            out["result"] = r if isinstance(r, dict) else (getattr(r, "to_dict", lambda: {})() if hasattr(r, "to_dict") else {})
    return out


def _run_expectation_via_config(validator: Any, expectation_type: str, **kwargs: Any) -> dict[str, Any]:
    """Run expectation when validator has no direct expect_* method."""
    # 1) GE 1.11: validator.validate_expectation("expect_...") returns a callable that takes **kwargs
    try:
        validate_expectation = getattr(validator, "validate_expectation", None)
        if callable(validate_expectation):
            evr = validate_expectation(expectation_type)(**kwargs)
            return _validator_result_to_dict(evr)
    except Exception as e:
        logger.debug("validator.validate_expectation failed: %s", e)

    # 2) GE 1.11 Batch: batch.validate(expectation_instance) when object has .validate but no graph_validate
    if not hasattr(validator, "graph_validate") and hasattr(validator, "validate") and callable(validator.validate):
        meta = None
        try:
            from great_expectations.expectations.registry import get_expectation_impl  # type: ignore
            impl = get_expectation_impl(expectation_type)
            meta = kwargs.pop("meta", None)
            expectation_instance = impl(**kwargs, meta=meta or {})
            evr = validator.validate(expectation_instance)
            return _validator_result_to_dict(evr)
        except Exception as e:
            logger.debug("batch.validate(expectation) failed: %s", e)
            if meta is not None:
                kwargs.setdefault("meta", meta)

    # 3) Run via get_expectation_impl + expectation.validate_(validator): Validator with no validate_expectation attr
    last_error: str | None = None
    meta = None
    try:
        from great_expectations.expectations.registry import get_expectation_impl  # type: ignore
        impl = get_expectation_impl(expectation_type)
        meta = kwargs.pop("meta", None)
        expectation_instance = impl(**kwargs, meta=meta or {})
        if hasattr(expectation_instance, "validate_") and callable(getattr(expectation_instance, "validate_")):
            evr = expectation_instance.validate_(
                validator=validator,
                suite_parameters=None,
                data_context=getattr(validator, "_data_context", None),
                runtime_configuration={},
            )
            return _validator_result_to_dict(evr)
    except Exception as e:
        last_error = str(e)
        logger.debug("get_expectation_impl + validate_ failed: %s", e)
        if meta is not None:
            kwargs.setdefault("meta", meta)

    return {"success": False, "result": {}, "exception": last_error or "Could not run expectation (validate/validate_expectation not available)."}


class _ValidatorWrapper:
    """Wrapper that makes a GE 1.x Validator behave like a legacy Dataset."""
    def __init__(self, v: Any) -> None:
        self._validator = v

    @property
    def columns(self) -> list[str]:
        """Pass-through to get column names from the underlying validator's data."""
        # Legacy v0.x PandasDataset/SqlAlchemyDataset
        if hasattr(self._validator, "columns"):
            cols = self._validator.columns
            if callable(cols):
                try:
                    return list(cols())
                except Exception:
                    pass
            else:
                try:
                    return list(cols)
                except Exception:
                    pass
        if hasattr(self._validator, "get_table_columns") and callable(self._validator.get_table_columns):
            try:
                return self._validator.get_table_columns()
            except Exception:
                pass
        
        # GE v1.x/v0.18+ Validator
        try:
            # Try to get from active batch data (if it's a dataframe or similar)
            batch = getattr(self._validator, "active_batch", None)
            if batch:
                data = getattr(batch, "data", None)
                if data is not None:
                    if hasattr(data, "columns"):
                        return list(data.columns)
                    if hasattr(data, "dataframe") and hasattr(data.dataframe, "columns"):
                        return list(data.dataframe.columns)
            
            # Try the execution engine
            engine = getattr(self._validator, "execution_engine", None)
            if engine and hasattr(engine, "get_batch_data"):
               pass
        except Exception:
            pass
        return []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("expect_"):
            # Try direct expect_* method first (legacy PandasDataset / some GE validators)
            method = getattr(self._validator, name, None)
            if callable(method):
                def _run(**kwargs: Any) -> dict[str, Any]:
                    evr = method(**kwargs)
                    return _validator_result_to_dict(evr)
                return _run
            # GE 1.11: validator.validate_expectation(name)(**kwargs) or ExpectationConfiguration fallback
            def _run_via_config(**kwargs: Any) -> dict[str, Any]:
                return _run_expectation_via_config(self._validator, name, **kwargs)
            return _run_via_config
        raise AttributeError(name)


def _pandas_df_to_ge_v1_validator_wrapper(df: Any) -> tuple[Any | None, str | None]:
    """
    Build a GE Validator over a pandas DataFrame and return a wrapper that exposes
    expect_* methods returning legacy dict (success, result). Works with GE 0.18+ and 1.x.
    Returns (wrapper or None, error_message or None).
    """
    errors: list[str] = []
    try:
        import great_expectations as gx  # type: ignore
        get_context = getattr(gx, "get_context", None)
        if get_context is None:
            return None, "great_expectations.get_context not found (check GE version)."
        ge_version = getattr(gx, "__version__", "unknown")
    except ImportError as e:
        return None, f"great_expectations import failed: {e!s}"
    except Exception as e:
        return None, f"great_expectations import error: {e!s}"

    # Context: try mode="ephemeral" first (0.18+, 1.x), then get_context() with no args
    context = None
    try:
        context = get_context(mode="ephemeral")
    except TypeError:
        try:
            context = get_context()
        except Exception as e:
            return None, f"get_context() failed: {e!s}"
    except Exception as e:
        errors.append(f"get_context(ephemeral): {e!s}")
        try:
            context = get_context()
        except Exception as e2:
            return None, f"get_context failed. {'; '.join(errors[-2:])}; last: {e2!s}"
    if context is None:
        return None, f"Could not create GE context. {'; '.join(errors[-3:])}"

    # Data source: GE 0.18 uses "sources", GE 1.x may use "data_sources"
    pandas_source = None
    for attr in ("sources", "data_sources"):
        src_mgr = getattr(context, attr, None)
        if src_mgr is None:
            continue
        add_pandas = getattr(src_mgr, "add_pandas", None)
        if callable(add_pandas):
            try:
                pandas_source = add_pandas("_dq_pandas")
                break
            except Exception as e:
                errors.append(f"add_pandas({attr!r}): {e!s}")
    if pandas_source is None:
        return None, "Context has no sources/data_sources.add_pandas. " + ("; ".join(errors[-2:]) if errors else "GE API may have changed.")

    validator = None
    # Use a unique asset name for read_dataframe so we don't conflict with any existing asset (GE 1.11: "batch" already exists)
    read_asset_name = "dq_runtime_batch"
    asset_name_legacy = "batch"

    # 1) read_dataframe FIRST (GE 1.11 returns Batch; 0.18 may return Validator). Use unique name so no "already exists".
    if hasattr(pandas_source, "read_dataframe"):
        try:
            validator = pandas_source.read_dataframe(df, asset_name=read_asset_name)
        except Exception as e:
            errors.append(f"read_dataframe: {e!s}")
            logger.debug("read_dataframe failed: %s", e)
    if validator is None and hasattr(pandas_source, "read_pandas"):
        try:
            validator = pandas_source.read_pandas(df, asset_name=read_asset_name)
        except Exception as e:
            errors.append(f"read_pandas: {e!s}")
            logger.debug("read_pandas failed: %s", e)

    # 2) Fluent (0.18 only): add_dataframe_asset(name) -> build_batch_request(dataframe=df) -> get_validator(batch_request=...)
    #    GE 1.11.2 has no build_batch_request(dataframe=...) and no get_batch_list_from_batch_request on context.
    if validator is None and hasattr(pandas_source, "add_dataframe_asset"):
        try:
            asset = pandas_source.add_dataframe_asset(name=asset_name_legacy)
            if hasattr(asset, "build_batch_request"):
                try:
                    br = asset.build_batch_request(dataframe=df)
                    if br is not None and getattr(context, "get_validator", None):
                        validator = context.get_validator(batch_request=br)
                except TypeError:
                    pass
            if validator is None and hasattr(asset, "get_batch"):
                batch = asset.get_batch(dataframe=df)
                if getattr(context, "get_validator", None):
                    validator = context.get_validator(batch_list=[batch])
        except Exception as e:
            errors.append(f"fluent build_batch_request: {e!s}")
            logger.debug("fluent build_batch_request failed: %s", e)

    # 3) RuntimeBatchRequest (0.18 only; GE 1.11 context has no get_batch_list_from_batch_request)
    if validator is None and getattr(context, "get_batch_list_from_batch_request", None):
        try:
            from great_expectations.core.batch import RuntimeBatchRequest  # type: ignore
            batch_request = RuntimeBatchRequest(
                datasource_name="_dq_pandas",
                data_connector_name="default_runtime_data_connector",
                data_asset_name=asset_name_legacy,
                runtime_parameters={"batch_data": df},
                batch_identifiers={"default_identifier_name": "default"},
            )
            batches = context.get_batch_list_from_batch_request(batch_request=batch_request)
            if batches and getattr(context, "get_validator", None):
                validator = context.get_validator(batch_list=batches)
        except Exception as e:
            errors.append(f"RuntimeBatchRequest: {e!s}")
            logger.debug("RuntimeBatchRequest path failed: %s", e)

    if validator is None:
        last = "; ".join(errors[-4:]) if errors else "no details"
        return None, f"Could not create Validator from DataFrame (GE {ge_version}). Last errors: {last}"

    # If we got a Batch (GE 1.11: read_dataframe returns Batch; no graph_validate). Either convert to Validator or use Batch.validate().
    if not hasattr(validator, "graph_validate"):
        converted = None
        try:
            if getattr(context, "get_validator", None):
                converted = context.get_validator(batch_list=[validator])
        except Exception as e:
            logger.debug("get_validator(batch_list=[...]) failed: %s", e)
        if converted is not None and hasattr(converted, "graph_validate"):
            validator = converted
        else:
            try:
                if getattr(context, "get_validator", None):
                    converted = context.get_validator(batch=validator)
                    if converted is not None and hasattr(converted, "graph_validate"):
                        validator = converted
            except Exception as e:
                logger.debug("get_validator(batch=...) failed: %s", e)
        # GE 1.11: keep Batch and use batch.validate(expectation) in the wrapper; do not fail.

    if validator is None:
        last = "; ".join(errors[-4:]) if errors else "no details"
        return None, f"Could not create Validator from DataFrame (GE {ge_version}). Last errors: {last}"

    return _ValidatorWrapper(validator), None


def _sql_to_ge_v1_validator_wrapper(engine: Any, query: str, connect_args: dict[str, Any] | None = None, create_engine_kwargs: dict[str, Any] | None = None) -> tuple[Any | None, str | None]:
    """
    Build a native SQL GE Validator using the Fluent API (GX 1.x).
    Uses render_as_string(hide_password=False) to preserve credentials (e.g Databricks token).
    Returns (wrapper or None, error_message or None).
    """
    try:
        import great_expectations as gx
        import uuid
        context = gx.get_context(mode="ephemeral")

        ds_name = f"native_sql_{uuid.uuid4().hex[:8]}"
        dialect_name = engine.dialect.name.lower()
        src_mgr = context.data_sources
        datasource = None

        # CRITICAL: Use render_as_string(hide_password=False) to get full URL with token/password.
        # str(engine.url) is a security feature that MASKS credentials, causing 401 for Databricks.
        try:
            full_conn_str = engine.url.render_as_string(hide_password=False)
        except Exception:
            full_conn_str = str(engine.url)  # Last resort — may fail for secure warehouses

        # Dialect-specific datasource methods in GX 1.x Fluent API
        methods_to_try = ["add_sql"]
        if dialect_name == "bigquery":
            methods_to_try.insert(0, "add_bigquery")
        elif dialect_name == "snowflake":
            methods_to_try.insert(0, "add_snowflake")
        elif dialect_name == "databricks":
            methods_to_try.insert(0, "add_databricks")

        # Try specialized or generic SQL datasource
        attempted_errors = []
        for method_name in methods_to_try:
            if hasattr(src_mgr, method_name):
                try:
                    # In GX 1.11+, both specialized (add_bigquery) and generic (add_sql) 
                    # are strict Pydantic models. They DO NOT accept 'create_engine_kwargs'.
                    # They accept 'kwargs', which is passed down to the engine.
                    gx_params = {
                        "name": ds_name,
                        "connection_string": full_conn_str,
                    }
                    merged_kwargs = {}
                    if connect_args:
                        merged_kwargs["connect_args"] = connect_args
                    if create_engine_kwargs:
                        merged_kwargs.update(create_engine_kwargs)
                    if merged_kwargs:
                        gx_params["kwargs"] = merged_kwargs
                    
                    # Call the factory method (add_bigquery, add_sql, etc.)
                    datasource = getattr(src_mgr, method_name)(**gx_params)
                    
                    if datasource:
                        logger.info(f"GX 1.x: Successfully created datasource via '{method_name}' for dialect '{dialect_name}'")
                        break
                except Exception as e:
                    err_msg = f"'{method_name}' failed: {e!s}"
                    attempted_errors.append(err_msg)
                    logger.debug(f"GX datasource attempt failed: {err_msg}")
        
        if datasource is None:
            details = "; ".join(attempted_errors) if attempted_errors else f"Methods {methods_to_try} not found on GX context."
            return None, f"GX 1.x: No compatible datasource factory succeeded for dialect '{dialect_name}'. Details: {details}"

        # Add query as asset and get validator
        try:
            asset = datasource.add_query_asset(name="dq_query_asset", query=query)
            batch_request = asset.build_batch_request()
            validator = context.get_validator(batch_request=batch_request)
            logger.info(f"GX 1.x: Native SQL validator ready for dialect '{dialect_name}'")
            return _ValidatorWrapper(validator), None
        except Exception as e:
            logger.warning(f"GX 1.x: Failed to create validator from query asset for '{dialect_name}': {e}")
            return None, f"GX 1.x Validator Error: {e!s}"
    except Exception as e:
        logger.warning(f"GX 1.x Fluent SQL Validator failed for '{engine.dialect.name}': {e}")
        return None, f"GX Fluent SQL Validator failed: {e!s}"


def _sql_batch_to_pandas_dataset(
    engine: Any, query: str, params: dict[str, Any]
) -> tuple[Any | None, str | None]:
    """
    Execute the SQL query with the engine, load result into a pandas DataFrame,
    then wrap in a GE PandasDataset. Used when SqlAlchemyDataset(custom_sql=...) is not
    supported (e.g. Databricks) so scheduler and manual runs both work.
    Returns (dataset or None, error_message or None).
    """
    try:
        import pandas as pd  # type: ignore
        from sqlalchemy import text  # type: ignore
    except Exception as e:
        return None, f"pandas/sqlalchemy import failed: {e!s}"
    try:
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params or {})
    except Exception as e:
        logger.warning("Failed to execute batch query for pandas fallback: %s", e)
        return None, f"Query execution failed: {e!s}"
    if df is None:
        return None, "Query returned None."
    # Prefer great_expectations.dataset.PandasDataset (legacy v0.x API)
    try:
        from great_expectations.dataset import PandasDataset  # type: ignore
        return PandasDataset(df), None
    except Exception as e:
        pass
    try:
        from great_expectations.core import PandasDataset  # type: ignore
        return PandasDataset(df), None
    except Exception as e:
        pass
    try:
        import great_expectations as ge  # type: ignore
        if hasattr(ge, "from_pandas"):
            return ge.from_pandas(df), None
        if hasattr(ge, "PandasDataset"):
            return ge.PandasDataset(df), None
    except Exception as e:
        pass
    # GE v1.x: Validator API (PandasDataset removed in v1)
    try:
        wrapper, ge_v1_err = _pandas_df_to_ge_v1_validator_wrapper(df)
        if wrapper is not None:
            return wrapper, None
        if ge_v1_err:
            return None, f"GE v1 Validator: {ge_v1_err}"
    except Exception as e:
        return None, f"GE v1 Validator failed: {e!s}"
    return None, "Great Expectations PandasDataset/from_pandas not available."


def _compare_query_values(
    actual: Any, expected: str, operator: str
) -> tuple[bool, str]:
    """Compare actual vs expected using operator (mirrors frontend SqlQueryEditor)."""
    if operator in ("is_null", "is_not_null"):
        is_null = actual is None or (isinstance(actual, float) and actual != actual)
        if operator == "is_null":
            return is_null, "Value is NULL" if is_null else f"Value is not NULL (got: {actual})"
        return not is_null, "Value is not NULL" if not is_null else "Value is NULL"
    if actual is None and operator not in ("equals", "not_equals"):
        return False, "Actual value is NULL"
    actual_str = str(actual) if actual is not None else ""
    try:
        actual_num = float(actual) if actual is not None else float("nan")
        expected_num = float(expected)
        use_numeric = not (actual_num != actual_num or expected_num != expected_num)
    except (TypeError, ValueError):
        use_numeric = False
    if operator == "equals":
        if use_numeric and actual_num == expected_num:
            return True, f"{actual} = {expected}"
        if not use_numeric and actual_str == expected:
            return True, f"{actual_str!r} = {expected!r}"
        return False, f"{actual_str!r} != {expected!r}"
    if operator == "not_equals":
        if use_numeric and actual_num != expected_num:
            return True, f"{actual} != {expected}"
        if not use_numeric and actual_str != expected:
            return True, f"{actual_str!r} != {expected!r}"
        return False, f"{actual_str!r} = {expected!r}"
    if not use_numeric:
        return False, f"Cannot compare non-numeric for operator {operator!r}"
    if operator == "greater_than":
        return actual_num > expected_num, f"{actual_num} > {expected_num}" if actual_num > expected_num else f"{actual_num} <= {expected_num}"
    if operator == "greater_than_or_equal":
        return actual_num >= expected_num, f"{actual_num} >= {expected_num}" if actual_num >= expected_num else f"{actual_num} < {expected_num}"
    if operator == "less_than":
        return actual_num < expected_num, f"{actual_num} < {expected_num}" if actual_num < expected_num else f"{actual_num} >= {expected_num}"
    if operator == "less_than_or_equal":
        return actual_num <= expected_num, f"{actual_num} <= {expected_num}" if actual_num <= expected_num else f"{actual_num} > {expected_num}"
    if operator == "row_count":
        return actual_num == expected_num, f"Row count {actual_num} vs expected {expected_num}"
    return False, f"Unknown operator: {operator!r}"


def _qe_parse_assertion(kwargs: dict[str, Any]) -> tuple[str, str, str, str | None]:
    assertion = kwargs.get("assertion")
    if isinstance(assertion, dict):
        operator = assertion.get("operator") or kwargs.get("operator") or "equals"
        expected_value_str = (
            assertion.get("expectedValue")
            or assertion.get("expected_value")
            or kwargs.get("expectedValue")
            or kwargs.get("expected_value")
            or ""
        ).strip()
        assert_mode = (
            assertion.get("assertMode")
            or assertion.get("assert_mode")
            or kwargs.get("assertMode")
            or kwargs.get("assert_mode")
            or "first_value"
        )
        assert_column = (
            assertion.get("assertColumn")
            or assertion.get("assert_column")
            or kwargs.get("assertColumn")
            or kwargs.get("assert_column")
        )
    else:
        operator = kwargs.get("operator") or "equals"
        expected_value_str = (kwargs.get("expectedValue") or kwargs.get("expected_value") or "").strip()
        assert_mode = kwargs.get("assertMode") or kwargs.get("assert_mode") or "first_value"
        assert_column = kwargs.get("assertColumn") or kwargs.get("assert_column")
    return str(operator), expected_value_str, str(assert_mode), assert_column


def _qe_fetch_rows(res: Any, assert_mode: str) -> tuple[list[Any], list[str], int]:
    """Read result rows without modifying the user's SQL (fetch strategy only)."""
    columns = list(res.keys()) if hasattr(res, "keys") else []
    mode = (assert_mode or "first_value").lower()
    if mode in ("first_value", "no_values"):
        row = res.fetchone()
        rows = [row] if row is not None else []
        return rows, columns, len(rows)
    rows = res.fetchmany(100_000)
    return rows, columns, len(rows)


def _execute_query_expectation(
    rule: RuleConfig,
    batch: Any,
    *,
    execution_context: Any | None = None,
) -> _RuleExecutionOutcome:
    """
    Execute QueryExpectations rule: run the rule's SQL and compare result to expected.
    Uses batch's sqlalchemy_url; operator/expectedValue/assertMode from rule.kwargs.
    When enabled, resolves {{parameter}} templates via dynamic_rule_sql before execution.
    """
    from app.services.dynamic_rule_sql.execution_context import build_execution_context
    from app.services.dynamic_rule_sql.resolve_for_execution import (
        effective_rule_meta,
        resolve_rule_sql_for_execution,
    )

    kwargs = dict(rule.kwargs or {})
    settings = get_settings()
    ctx = execution_context
    if ctx is None:
        ctx = build_execution_context(
            execution_request=None,
            settings=settings,
            datasource=getattr(batch, "datasource", None),
        )

    resolved = resolve_rule_sql_for_execution(rule, execution_context=ctx, settings=settings)
    dynamic_details: dict[str, Any] = {}
    if resolved.used_dynamic_engine:
        dynamic_details["dynamic_sql"] = {
            "engine_version": int(effective_rule_meta(rule).get("sql_engine_version") or 1),
            "template_hash": resolved.template_hash,
            "used_dynamic_engine": True,
        }
        if resolved.sql_template:
            dynamic_details["sql_template"] = resolved.sql_template
        if resolved.resolved_parameters:
            dynamic_details["resolved_parameters"] = resolved.resolved_parameters
        if resolved.warnings:
            dynamic_details["dynamic_sql_warnings"] = resolved.warnings

    if resolved.errors:
        err0 = resolved.errors[0]
        return _RuleExecutionOutcome(
            status="ERROR",
            details={
                "error": err0.get("message") or "SQL template resolution failed.",
                "error_code": err0.get("code"),
                "resolution_errors": resolved.errors,
                "expectation": "QueryExpectations",
                "safe": False,
                "sql": resolved.sql,
                **dynamic_details,
            },
            unexpected_count=None,
            total_count=None,
        )

    sql = (resolved.sql or "").strip()
    if not sql:
        return _RuleExecutionOutcome(
            status="ERROR",
            details={
                "error": "QueryExpectations requires 'sql' in rule kwargs.",
                "expectation": "QueryExpectations",
                **dynamic_details,
            },
            unexpected_count=None,
            total_count=None,
        )

    operator, expected_value_str, assert_mode, assert_column = _qe_parse_assertion(kwargs)

    # zero-trust SQL safety validation (static path; dynamic path already validated)
    from app.services.sql_validator import SQLSafetyValidator

    if not resolved.used_dynamic_engine:
        validation = SQLSafetyValidator.validate(sql)
        if validation["status"] == "rejected":
            return _RuleExecutionOutcome(
                status="ERROR",
                details={"error": validation["reason"], "expectation": "QueryExpectations", "safe": False},
                unexpected_count=None,
                total_count=None,
            )

    def _qe_details(base: dict[str, Any]) -> dict[str, Any]:
        out = dict(base)
        out.setdefault("expectation", "QueryExpectations")
        out["sql"] = sql
        out.update(dynamic_details)
        return out

    url = getattr(batch, "sqlalchemy_url", None) if batch else None
    if not url:
        return _RuleExecutionOutcome(
            status="ERROR",
            details={"error": "No sqlalchemy_url on batch; cannot run query.", "expectation": "QueryExpectations"},
            unexpected_count=None,
            total_count=None,
        )
    try:
        from sqlalchemy import create_engine, text  # type: ignore
    except Exception as e:
        return _RuleExecutionOutcome(
            status="ERROR",
            details={"error": "SQLAlchemy not available.", "exception": str(e)},
            unexpected_count=None,
            total_count=None,
        )

    shared_engine = getattr(batch, "shared_engine", None)
    owns_engine = shared_engine is None
    connect_args = dict(getattr(batch, "connect_args", None) or {})
    if "databricks" in url:
        connect_args.setdefault("http_timeout", 60)

    if owns_engine:
        create_engine_kwargs = getattr(batch, "create_engine_kwargs", None) or {}
        engine = create_engine(
            url,
            pool_pre_ping=True,
            connect_args=connect_args,
            pool_recycle=300,
            pool_timeout=30,
            **create_engine_kwargs,
        )
    else:
        engine = shared_engine

    try:
        with engine.connect() as conn:
            _record_warehouse_sql_execute()
            res = conn.execute(text(sql))
            rows, columns, row_count = _qe_fetch_rows(res, assert_mode)
    except Exception as e:
        logger.warning("QueryExpectations SQL failed: %s", e)
        return _RuleExecutionOutcome(
            status="ERROR",
            details=_qe_details({"error": "Query execution failed.", "exception": str(e)}),
            unexpected_count=None,
            total_count=None,
        )
    finally:
        if owns_engine:
            try:
                engine.dispose()
            except Exception:
                pass

    # UI stores assertion config under kwargs["assertion"] (operator, expectedValue, assertMode, assertColumn)

    # no_values: pass if 0 rows
    if assert_mode == "no_values":
        passed = row_count == 0
        details = _qe_details(
            {
                "success": passed,
                "result": {
                    "observed_value": row_count,
                    "element_count": row_count,
                    "unexpected_count": 0 if passed else row_count,
                },
            }
        )
        return _RuleExecutionOutcome(
            status=_status_from_success(passed),
            details=details,
            unexpected_count=0 if passed else row_count,
            total_count=row_count,
            actual_value=_extract_actual_value(details),
        )
    # row_count: compare row count to expected
    if assert_mode == "row_count":
        try:
            expected_num = int(expected_value_str) if expected_value_str else 0
        except ValueError:
            expected_num = 0
        passed, message = _compare_query_values(row_count, str(expected_num), "equals" if operator == "row_count" else operator)
        details = _qe_details(
            {
                "success": passed,
                "result": {"observed_value": row_count, "element_count": row_count, "message": message},
            }
        )
        return _RuleExecutionOutcome(
            status=_status_from_success(passed),
            details=details,
            unexpected_count=0 if passed else abs(row_count - expected_num),
            total_count=row_count,
            actual_value=_extract_actual_value(details),
        )
    # first_value / all_values / any_value: use first row
    if not rows:
        details = _qe_details(
            {"success": False, "result": {"observed_value": None, "message": "Query returned 0 rows."}}
        )
        return _RuleExecutionOutcome(status="FAIL", details=details, unexpected_count=1, total_count=0)
    col_idx = 0
    if assert_column and columns:
        try:
            col_idx = columns.index(assert_column)
        except ValueError:
            col_idx = 0
    first_val = rows[0][col_idx] if rows else None
    passed, message = _compare_query_values(first_val, expected_value_str, operator)
    details = _qe_details(
        {
            "success": passed,
            "result": {"observed_value": first_val, "element_count": row_count, "message": message},
        }
    )
    return _RuleExecutionOutcome(
        status=_status_from_success(passed),
        details=details,
        unexpected_count=0 if passed else 1,
        total_count=row_count,
        actual_value=_extract_actual_value(details),
    )


# Expectations that accept a single "column" (GE API). When rule has "columns" (list),
# we run once per column and aggregate. Expectations that natively take "columns" are not listed.
_SINGLE_COLUMN_EXPECTATIONS = frozenset({
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_be_null",
    "expect_column_proportion_of_non_null_values_to_be_between",
    "expect_column_to_exist",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_match_regex",
    "expect_column_distinct_values_to_be_in_set",
    "expect_column_distinct_values_to_contain_set",
    "expect_column_distinct_values_to_equal_set",
    "expect_column_unique_value_count_to_be_between",
    "expect_column_min_to_be_between",
    "expect_column_max_to_be_between",
    "expect_column_mean_to_be_between",
    "expect_column_median_to_be_between",
    "expect_column_stdev_to_be_between",
    "expect_column_sum_to_be_between",
    "expect_column_values_to_be_in_type_list",
    "expect_column_values_to_be_of_type",
    "expect_column_value_lengths_to_be_between",
    "expect_column_value_lengths_to_equal",
    "expect_column_values_to_match_like_pattern",
    "expect_column_values_to_match_like_pattern_list",
    "expect_column_z_scores_to_be_less_than",
    "expect_column_kl_divergence_to_be_less_than",
})


def _default_condition_parser_for_dataset(dataset: Any) -> str:
    """
    Return default condition_parser for row_condition based on dataset type.
    Pandas-backed (PandasDataset or our GE v1 validator from pandas) use "pandas";
    Spark/SQL use "great_expectations__experimental__".
    """
    if dataset is None:
        return "great_expectations__experimental__"
    name = type(dataset).__name__
    if "PandasDataset" in name:
        return "pandas"
    # Our _ValidatorWrapper from _pandas_df_to_ge_v1_validator_wrapper is pandas-backed
    if name == "_ValidatorWrapper":
        return "pandas"
    return "great_expectations__experimental__"


def _fetch_latest_partition_value(batch: Any, column: str) -> str | None:
    """Run SELECT MAX(col) FROM table using batch connection/dataframe."""
    try:
        # 1. Spark path
        if hasattr(batch, "dataframe") and getattr(batch, "dataframe") is not None:
            df = getattr(batch, "dataframe")
            try:
                from pyspark.sql.functions import max as spark_max
                res = df.select(spark_max(column)).collect()
                if res and res[0][0]:
                    val = res[0][0]
                    if hasattr(val, "strftime"): return val.strftime("%Y-%m-%d")
                    return str(val).split(" ")[0] # Basic date extraction
            except Exception as e:
                logger.debug(f"Spark latest partition fetch failed: {e}")

        # 2. SQL path
        url = getattr(batch, "sqlalchemy_url", None)
        query = getattr(batch, "query", "")
        connect_args = getattr(batch, "connect_args", None) or {}
        
        if url and query:
            from sqlalchemy import create_engine, text
            # We wrap the existing batch query as a subquery to avoid needing to parse the table name
            sub = f"SELECT MAX({column}) FROM ({query}) AS _partition_sub"
            # Pass connect_args (crucial for BigQuery service account JSON)
            engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
            try:
                with engine.connect() as conn:
                    res = conn.execute(text(sub)).scalar()
                    if res:
                        if hasattr(res, "strftime"): return res.strftime("%Y-%m-%d")
                        return str(res).split(" ")[0]
            finally:
                engine.dispose()
    except Exception as e:
        logger.warning(f"Failed to resolve latest partition for {column}: {e}")
    return None


def _resolve_row_condition_placeholders(row_condition: str, batch: Any) -> str:
    if not row_condition or "{{" not in row_condition:
        return row_condition
    
    import re
    # Match {{ LATEST_PARTITION:column_name }}
    pattern = r"\{\{\s*LATEST_PARTITION:([a-zA-Z0-9_]+)\s*\}\}"
    matches = re.findall(pattern, row_condition)
    if not matches:
        return row_condition
        
    final_cond = row_condition
    for col in matches:
        latest_val = _fetch_latest_partition_value(batch, col)
        if latest_val:
            # Build pattern outside f-string (backslash not allowed in f-string in Python < 3.12)
            escaped_col = re.escape(col)
            col_pattern = r"\{\{\s*LATEST_PARTITION:" + escaped_col + r"\s*\}\}"
            final_cond = re.sub(col_pattern, str(latest_val), final_cond)
            logger.info(f"Resolved LATEST_PARTITION:{col} to {latest_val}")
            
    return final_cond


def _inject_row_condition_to_sql(query: str, row_condition: str) -> str:
    """
    Safely append a row_condition to a SQL query (push-down).
    If query already has WHERE, append with AND. Otherwise add WHERE.
    Handles basic LIMIT cases.
    """
    import re
    if not row_condition:
        return query
    
    q = query.strip()
    if q.endswith(";"):
        q = q[:-1].strip()
        
    lower_q = q.lower()
    
    # Heuristic: Find where to insert the WHERE/AND clause (before LIMIT, ORDER BY, GROUP BY)
    insert_at = len(q)
    for keyword in [r"\s+LIMIT\s+", r"\s+ORDER\s+BY\s+", r"\s+GROUP\s+BY\s+"]:
        match = re.search(keyword, q, re.IGNORECASE)
        if match and match.start() < insert_at:
            insert_at = match.start()
            
    prefix = q[:insert_at]
    suffix = q[insert_at:]
    
    if " WHERE " in prefix.upper():
        return f"{prefix} AND ({row_condition}){suffix}"
    else:
        return f"{prefix} WHERE {row_condition}{suffix}"


def _resolve_dynamic_expectation_kwargs(
    kwargs: dict[str, Any],
    execution_context: Any | None,
) -> None:
    """Resolve allowlisted dynamic tokens in min_value/max_value (e.g. AI ``$CURRENT_DATE - 7 days``)."""
    try:
        from app.services.dynamic_rule_sql.expressions import resolve_dynamic_parameter_value

        if execution_context is not None:
            as_of = execution_context.as_of
            tz = execution_context.execution_timezone
        else:
            from app.core.config import get_settings
            from app.services.dynamic_rule_sql.execution_context import build_execution_context

            ctx = build_execution_context(
                execution_request=None,
                settings=get_settings(),
                datasource=None,
            )
            as_of = ctx.as_of
            tz = ctx.execution_timezone

        for key in ("min_value", "max_value", "value", "threshold"):
            if key not in kwargs:
                continue
            raw = kwargs[key]
            if isinstance(raw, str) and len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
                try:
                    kwargs[key] = date.fromisoformat(raw)
                    continue
                except ValueError:
                    pass
            kwargs[key] = resolve_dynamic_parameter_value(
                raw,
                as_of=as_of,
                execution_timezone=tz,
            )
    except Exception as e:
        logger.warning("Dynamic parameter resolution failed: %s", e)


def _ensure_condition_parser(kwargs: dict[str, Any], dataset: Any) -> None:
    """
    Handle row_condition and condition_parser logic:
    - If row_condition is empty/missing: Remove both to use default behavior (no filter).
    - If row_condition is provided but parser is missing/empty: Supply engine-specific default
      to ensure Great Expectations 1.x validation passes.
    - If both are provided and non-empty: Use them exactly as given.
    """
    row_cond = kwargs.get("row_condition")
    parser = kwargs.get("condition_parser")

    # If row_condition is missing, null, or empty string, remove both for 'default' (no filter) execution
    if not row_cond or not (isinstance(row_cond, str) and row_cond.strip()):
        kwargs.pop("row_condition", None)
        kwargs.pop("condition_parser", None)
        return

    # row_condition is present. If condition_parser is missing/empty, use engine default.
    # If the user provided a specific non-empty parser, we leave it untouched.
    if not parser or (isinstance(parser, str) and parser.strip() in ("", "__default__")):
        kwargs["condition_parser"] = _default_condition_parser_for_dataset(dataset)


def _is_column_param_key(key: str) -> bool:
    kl = key.lower()
    return kl in {"column", "columns", "column_list", "column_set", "column_a", "column_b"} or "column" in kl


def _bind_column_params_in_place(d: dict[str, Any], col_map: dict[str, str]) -> None:
    """Rewrite column-name fields to match warehouse physical casing."""
    for k, v in list(d.items()):
        if _is_column_param_key(k):
            if isinstance(v, str) and v.lower() in col_map:
                d[k] = col_map[v.lower()]
            elif isinstance(v, list):
                d[k] = [
                    col_map.get(str(x).lower(), x) if isinstance(x, str) else x for x in v
                ]
        elif isinstance(v, dict):
            _bind_column_params_in_place(v, col_map)


def _bind_rules_to_physical_columns(
    rules: list[Any],
    physical_columns: list[str],
) -> list[Any]:
    if not physical_columns:
        return rules
    col_map = {c.lower(): c for c in physical_columns}
    bound: list[Any] = []
    for rule in rules:
        nr = rule.model_copy()
        if nr.column and nr.column.lower() in col_map:
            nr.column = col_map[nr.column.lower()]
        if nr.columns:
            nr.columns = [col_map.get(c.lower(), c) for c in nr.columns]
        if nr.kwargs:
            kwargs = dict(nr.kwargs)
            _bind_column_params_in_place(kwargs, col_map)
            nr.kwargs = kwargs
        bound.append(nr)
    return bound


def _normalize_expectation_columns(dataset: Any, kwargs: dict[str, Any]):
    """
    Auto-correct column casing if a case-insensitive match is found.
    This helps solve issues with Snowflake (uppercase) vs Pandas (case-sensitive).
    """
    available_cols = []
    
    # Safely get columns from dataset (could be property or method)
    raw_columns = getattr(dataset, "columns", None)
    if raw_columns is not None:
        if callable(raw_columns):
            try:
                available_cols = list(raw_columns())
            except Exception:
                pass
        else:
            try:
                available_cols = list(raw_columns)
            except Exception:
                pass
    
    # Fallback to internal wrapper attribute if present
    if not available_cols and hasattr(dataset, "get_table_columns"):
        try:
            available_cols = dataset.get_table_columns()
        except Exception:
            pass
    
    if not available_cols: return

    # Normalize 'column' and any dynamic keys containing 'column' (e.g. column_A, column_B, p_column)
    for key in list(kwargs.keys()):
        val = kwargs[key]
        if val is not None and isinstance(val, str) and ("column" in key.lower()):
            if val not in available_cols:
                matches = [c for c in available_cols if str(c).upper() == val.upper()]
                if len(matches) == 1:
                    logger.info("Auto-correcting column casing for %s: %r -> %r", key, val, matches[0])
                    kwargs[key] = matches[0]

    # Normalize column lists
    for key in ("columns", "column_list"):
        if key in kwargs and isinstance(kwargs[key], list):
            new_list = []
            for col in kwargs[key]:
                if col is not None and str(col) not in available_cols:
                    matches = [c for c in available_cols if str(c).upper() == str(col).upper()]
                    if len(matches) == 1:
                        logger.info("Auto-correcting column casing in %s: %r -> %r", key, col, matches[0])
                        new_list.append(matches[0])
                    else:
                        new_list.append(col)
                else:
                    new_list.append(col)
            kwargs[key] = new_list


def _normalize_expectation_parameters(dataset: Any, expectation: str, kwargs: dict[str, Any]):
    """
    Ensure expectation parameters (like min_value, max_value, value_set) match the 
    actual type of the column in the dataset to avoid GX/Pandas type mismatch errors.
    """
    column = kwargs.get("column")
    if not column:
        return

    # 1. Resolve available column type (Pandas-backed datasets are most sensitive)
    col_type_str = None
    df = None
    try:
        # Legacy PandasDataset
        if hasattr(dataset, "active_batch") and dataset.active_batch:
             df = getattr(dataset.active_batch, "data", None)
        
        # Validator Wrapper / GE v1 Validator
        elif hasattr(dataset, "_validator") and dataset._validator:
             v = dataset._validator
             batch = getattr(v, "active_batch", None)
             if batch:
                 df = getattr(batch, "data", None)
                 # GX 1.x PandasBatchData wrapper
                 if df is not None and not hasattr(df, "dtypes") and hasattr(df, "dataframe"):
                     df = df.dataframe
        
        # Fallback: check if dataset IS the dataframe
        if df is None and hasattr(dataset, "dtypes"):
            df = dataset

        if df is not None and hasattr(df, "dtypes"):
            # Direct match
            if column in df.columns:
                col_type_str = str(df.dtypes[column]).lower()
            else:
                # Case-insensitive column search
                matches = [c for c in df.columns if str(c).upper() == str(column).upper()]
                if len(matches) == 1:
                    col_type_str = str(df.dtypes[matches[0]]).lower()
                    column = matches[0]
                    kwargs["column"] = column
            
            # 1b. Handle Object/Generic types by peeking
            if col_type_str and "object" in col_type_str:
                try:
                    non_nulls = df[column].dropna()
                    if not non_nulls.empty:
                        first_val = non_nulls.iloc[0]
                        val_type = type(first_val)
                        col_type_str = val_type.__name__.lower()
                        logger.info("Inferred object column %r internal type: %s (value: %r)", column, col_type_str, first_val)
                        
                        # If a numeric expectation is applied to a string-containing column, 
                        # we MUST cast the column to properly run the rule.
                        if "str" in col_type_str and expectation in (
                            "expect_column_values_to_be_between", 
                            "expect_column_min_to_be_between",
                            "expect_column_max_to_be_between"
                        ):
                             try:
                                 import pandas as pd
                                 # Try to convert column to numeric for this run
                                 df[column] = pd.to_numeric(df[column], errors="coerce")
                                 col_type_str = str(df.dtypes[column]).lower()
                                 logger.info("Auto-casted column %r to numeric for rule execution", column)
                             except Exception as e:
                                 logger.debug("Failed auto-cast for %r: %s", column, e)
                except Exception as e:
                    logger.debug("Peeking failed for %r: %s", column, e)
    except Exception as e:
        logger.info("Failed to resolve column type for normalization: %s", e)

    if not col_type_str:
        # Final fallback for numeric expectations: assume float if likely numeric
        if any(key in kwargs for key in ("min_value", "max_value", "mostly", "value", "threshold")):
             logger.info("Using safe-normalization for likely numeric rule on column %r", column)
             col_type_str = "float" 
        else:
             return

    logger.info("Final normalization for rule %s on column %r (type: %s)", expectation, column, col_type_str)

    # 2. Normalize based on Expectation type or Parameter name
    is_float_col = any(t in col_type_str for t in ("float", "double", "decimal", "real", "number"))
    is_int_col = any(t in col_type_str for t in ("int", "long", "integer", "short"))
    is_date_col = any(t in col_type_str for t in ("date", "time", "timestamp"))

    # A) Range and Value expectations (min_value, max_value, value, etc.)
    # These often require exact type matching with the column
    numeric_keys = ("min_value", "max_value", "value", "mostly", "threshold", "p_value")
    
    # Check if the expectation is known to be numeric or uses these keys
    if expectation.startswith("expect_column_") or expectation.startswith("expect_table_"):
        for key in numeric_keys:
            val = kwargs.get(key)
            if val is not None:
                try:
                    # 'mostly' and 'p_value' are always floats (0.0 to 1.0)
                    if key in ("mostly", "p_value"):
                        if not isinstance(val, (float, complex)):
                            kwargs[key] = float(val)
                        continue

                    # Date/datetime bounds (from dynamic expression resolution)
                    if isinstance(val, (date, datetime)):
                        if isinstance(val, datetime) and is_date_col and not is_float_col:
                            kwargs[key] = val.date()
                        continue

                    # For others, match the column type
                    if is_date_col and not is_float_col and not is_int_col:
                        continue

                    if is_float_col and not isinstance(val, (float, complex)):
                        logger.debug("Normalizing %s to float for %s", key, expectation)
                        kwargs[key] = float(val)
                    elif is_int_col and not isinstance(val, (int, complex)):
                        f_val = float(val)
                        # Only cast to int if it's a whole number, otherwise keep as float (might be a mean/median)
                        if f_val.is_integer():
                            logger.debug("Normalizing %s to int for %s", key, expectation)
                            kwargs[key] = int(f_val)
                        else:
                            kwargs[key] = f_val
                except (ValueError, TypeError):
                    pass

    # B) Set expectations (value_set)
    if "value_set" in kwargs or expectation.endswith("_in_set"):
        value_set = kwargs.get("value_set")
        if isinstance(value_set, list) and len(value_set) > 0:
            try:
                if is_float_col:
                    kwargs["value_set"] = [float(x) if x is not None else None for x in value_set]
                elif is_int_col:
                    # Only convert to int if possible
                    new_set = []
                    for x in value_set:
                        if x is None:
                            new_set.append(None)
                        else:
                            f_x = float(x)
                            new_set.append(int(f_x) if f_x.is_integer() else f_x)
                    kwargs["value_set"] = new_set
                elif "str" in col_type_str or "object" in col_type_str or "char" in col_type_str:
                    kwargs["value_set"] = [str(x) if x is not None else None for x in value_set]
            except (ValueError, TypeError):
                pass


def _quote_table_identifier(table_name: str, dialect_name: str) -> str:
    dn = dialect_name.lower()
    if dn in ("databricks", "bigquery") and not table_name.startswith("`"):
        return ".".join(f"`{p}`" for p in table_name.split("."))
    if dn == "snowflake" and not table_name.startswith('"'):
        return ".".join(f'"{p}"' for p in table_name.split("."))
    return table_name


def _normalize_type_token(type_str: str) -> str:
    t = str(type_str).strip().lower()
    if "(" in t:
        t = t.split("(")[0].strip()
    aliases = {
        "int": "integer",
        "integer": "integer",
        "bigint": "bigint",
        "long": "bigint",
        "smallint": "integer",
        "tinyint": "integer",
        "float": "float",
        "double": "float",
        "real": "float",
        "decimal": "decimal",
        "numeric": "decimal",
        "string": "string",
        "varchar": "string",
        "char": "string",
        "text": "string",
        "boolean": "boolean",
        "bool": "boolean",
        "date": "date",
        "timestamp": "timestamp",
        "datetime": "timestamp",
    }
    return aliases.get(t, t)


def _warehouse_types_compatible(actual: str, expected: str) -> bool:
    a = _normalize_type_token(actual)
    e = _normalize_type_token(expected)
    if a == e:
        return True
    float_family = {"float", "double", "real"}
    int_family = {"integer", "bigint", "smallint", "tinyint"}
    string_family = {"string", "varchar", "char", "text"}
    if e in float_family and a in float_family | {"decimal", "numeric"}:
        return True
    if e in int_family and a in int_family:
        return True
    if e in string_family and a in string_family:
        return True
    return False


def _describe_warehouse_table(
    engine: Any,
    dialect_name: str,
    table_name: str | None,
) -> list[tuple[str, str | None]] | None:
    """Read column names (and types when present) from warehouse catalog metadata — no row scan."""
    if not table_name:
        return None
    from sqlalchemy import text as sa_text

    if expectation in EXTENDED_NATIVE_SQL_EXPECTATIONS:
        ext_res = execute_extended_native_sql(
            engine=engine,
            expectation=expectation,
            column=column,
            base_query=base_query,
            kwargs=kwargs,
            dialect_name=dialect_name,
            cached_column_names=cached_column_names,
        )
        if ext_res is not None:
            _record_warehouse_sql_execute()
        return ext_res

    dn = dialect_name.lower()
    if dn not in ("databricks", "snowflake"):
        return None
    try:
        metrics = get_metrics_collector()
        if metrics is not None:
            metrics.increment_describe()
        quoted = _quote_table_identifier(table_name, dn)
        with engine.connect() as conn:
            res = conn.execute(sa_text(f"DESCRIBE TABLE {quoted}"))
            columns: list[tuple[str, str | None]] = []
            for row in res.fetchall():
                if not row or not row[0]:
                    continue
                name = str(row[0]).strip()
                if name.startswith("#") or name.lower() in ("col_name", "data_type", "comment"):
                    continue
                dtype = str(row[1]).strip() if len(row) > 1 and row[1] is not None else None
                columns.append((name, dtype))
            return columns or None
    except Exception as exc:
        logger.debug("DESCRIBE TABLE schema lookup failed: %s", exc)
    return None


def _fetch_warehouse_column_names(
    engine: Any,
    dialect_name: str,
    table_name: str | None,
) -> list[str] | None:
    described = _describe_warehouse_table(engine, dialect_name, table_name)
    if not described:
        return None
    return [name for name, _ in described]


def _resolve_physical_column_name(column_names: list[str], requested: str) -> str | None:
    lookup = requested.lower()
    for name in column_names:
        if name.lower() == lookup:
            return name
    return None


def _fetch_warehouse_column_type(
    engine: Any,
    dialect_name: str,
    table_name: str | None,
    column_name: str,
    *,
    cached_column_types: dict[str, str] | None = None,
) -> str | None:
    if not table_name or not column_name:
        return None
    if cached_column_types:
        cached = cached_column_types.get(column_name.lower())
        if cached is not None:
            return cached
    described = _describe_warehouse_table(engine, dialect_name, table_name)
    if not described:
        return None
    col_lookup = column_name.lower()
    for name, dtype in described:
        if name.lower() == col_lookup:
            return dtype
    return None


def _column_existence_validation_result(
    *,
    success: bool,
    column: str,
    physical_column: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "unexpected_count": 0 if success else 1,
        "details": {
            "column": column,
            "physical_column": physical_column,
            "validation_mode": "warehouse_schema",
        },
    }
    if not success:
        result["missing_columns"] = [column]
    return {"success": success, "result": result}


def _type_validation_result(
    *,
    success: bool,
    expected_type: str,
    observed_type: str | None,
    column: str,
) -> dict[str, Any]:
    return {
        "success": success,
        "result": {
            "unexpected_count": 0 if success else 1,
            "observed_value": observed_type,
            "details": {
                "column": column,
                "expected_type": expected_type,
                "observed_type": observed_type,
                "validation_mode": "warehouse_schema",
            },
        },
    }


def _ge_execution_error_hint(
    expectation: str,
    exc: BaseException,
    kwargs: dict[str, Any],
    rule: Any | None = None,
) -> str | None:
    """Return a clearer hint when GE errors are misread (e.g. KeyError 'type' on Databricks)."""
    err_msg = str(exc).lower()
    if expectation == "expect_select_column_values_to_be_unique_within_record":
        if "column_list must contain at least two" in err_msg or "at least two columns" in err_msg:
            return (
                "This expectation requires at least two columns: it checks that values are unique "
                "across multiple columns within the same row. For a single-column uniqueness check, "
                "use 'Column values unique' (expect_column_values_to_be_unique) instead."
            )
    if expectation in ("expect_column_values_to_be_of_type", "expect_column_values_to_be_in_type_list"):
        if isinstance(exc, KeyError) and str(exc).strip("'\"") == "type":
            col = kwargs.get("column") or (getattr(rule, "column", None) if rule else None)
            expected = kwargs.get("type_") or kwargs.get("type_list")
            return (
                f"Great Expectations could not read column type metadata from the warehouse for "
                f"column {col!r}. This rule is now routed through native SQL on Databricks — restart "
                f"the backend and run again. Expected type: {expected!r}."
            )
    return None


def _execute_expectation_via_native_sql(
    engine: Any,
    expectation: str,
    column: str,
    base_query: str,
    kwargs: dict[str, Any],
    *,
    table_name: str | None = None,
    dialect_name: str | None = None,
    cached_column_names: list[str] | None = None,
    cached_column_types: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """
    Execute a GE expectation natively on the warehouse SQL engine — no GX library needed.
    Translates common Great Expectations to optimized SQL COUNT queries that run 100%
    inside Databricks/Snowflake/BigQuery compute.
    Returns a GE-compatible result dict, or None if the expectation is not supported natively.
    """
    from sqlalchemy import text as sa_text

    if expectation in EXTENDED_NATIVE_SQL_EXPECTATIONS:
        ext_res = execute_extended_native_sql(
            engine=engine,
            expectation=expectation,
            column=column,
            base_query=base_query,
            kwargs=kwargs,
            dialect_name=dialect_name,
            cached_column_names=cached_column_names,
        )
        if ext_res is not None:
            _record_warehouse_sql_execute()
        return ext_res

    row_cond = kwargs.get("row_condition", "")
    if row_cond and isinstance(row_cond, str) and row_cond.strip():
        base = f"SELECT * FROM ({base_query}) AS _base_rows WHERE {row_cond}"
    else:
        base = f"SELECT * FROM ({base_query}) AS _base_rows"

    mostly = float(kwargs.get("mostly", 1.0))
    dialect_name = (dialect_name or engine.dialect.name).lower()
    
    # Identifier quoting: BigQuery and Databricks use hierarchical backticks, Snowflake/Postgres use double quotes.
    # We apply local quoting logic to ensure identifiers like SESSION-ID or data-sentinel-project work.
    col = column
    if dialect_name in ("bigquery", "databricks") and col and not col.startswith("`"):
        parts = col.split(".")
        col = ".".join([f"`{p}`" for p in parts])
    elif dialect_name in ("snowflake", "postgresql") and col and not col.startswith('"'):
        parts = col.split(".")
        col = ".".join([f'"{p}"' for p in parts])

    count_total: str | None = None
    count_unexpected: str | None = None
    success: bool = False

    if expectation == "expect_column_values_to_be_null":
        count_total = "COUNT(*)"
        count_unexpected = f"SUM(CASE WHEN {col} IS NOT NULL THEN 1 ELSE 0 END)"
    elif expectation == "expect_column_values_to_not_be_null":
        count_total = "COUNT(*)"
        count_unexpected = f"SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END)"
    elif expectation == "expect_column_values_to_be_unique":
        count_total = "COUNT(*)"
        count_unexpected = f"COUNT(*) - COUNT(DISTINCT {col})"
    elif expectation == "expect_column_values_to_be_between":
        min_val = kwargs.get("min_value")
        max_val = kwargs.get("max_value")
        parts = []
        if min_val is not None:
            parts.append(f"{col} < {min_val}")
        if max_val is not None:
            parts.append(f"{col} > {max_val}")
        if not parts:
            return None
        out_of_range = " OR ".join(parts)
        count_total = "COUNT(*)"
        count_unexpected = f"SUM(CASE WHEN ({out_of_range}) THEN 1 ELSE 0 END)"
    elif expectation == "expect_table_row_count_to_be_between":
        min_val = kwargs.get("min_value", 0)
        max_val = kwargs.get("max_value")
        native_sql = f"SELECT COUNT(*) AS rc FROM ({base_query}) AS _row_ctr"
        with engine.connect() as conn:
            _record_warehouse_sql_execute()
            row = conn.execute(sa_text(native_sql)).fetchone()
            rc = int(row[0]) if row else 0
        success = rc >= (min_val or 0) and (max_val is None or rc <= max_val)
        logger.info(f"[Native SQL] {expectation}: row_count={rc}, success={success}")
        return {"success": success, "result": {"observed_value": rc, "element_count": rc, "unexpected_count": 0}}
    elif expectation in ("expect_column_min_to_be_between", "expect_column_max_to_be_between"):
        if not column:
            return None
        agg_fn = "MIN" if expectation == "expect_column_min_to_be_between" else "MAX"
        try:
            min_bound = float(kwargs["min_value"]) if kwargs.get("min_value") is not None else None
            max_bound = float(kwargs["max_value"]) if kwargs.get("max_value") is not None else None
        except (TypeError, ValueError):
            return None
        native_sql = f"SELECT {agg_fn}({col}) AS observed FROM ({base}) AS _agg"
        with engine.connect() as conn:
            _record_warehouse_sql_execute()
            row = conn.execute(sa_text(native_sql)).fetchone()
            observed = row[0] if row else None
        try:
            observed_num = float(observed) if observed is not None else None
        except (TypeError, ValueError):
            observed_num = None
        if observed_num is None:
            success = False
        elif min_bound is not None and max_bound is not None:
            success = min_bound <= observed_num <= max_bound
        elif min_bound is not None:
            success = observed_num >= min_bound
        elif max_bound is not None:
            success = observed_num <= max_bound
        else:
            success = True
        logger.info(
            "[Native SQL] %s on %r: observed=%s bounds=[%s,%s] success=%s",
            expectation,
            column,
            observed_num,
            min_bound,
            max_bound,
            success,
        )
        return {
            "success": success,
            "result": {
                "observed_value": observed_num,
                "element_count": 1,
                "unexpected_count": 0 if success else 1,
            },
        }
    elif expectation == "expect_column_values_to_be_of_type":
        expected_type = kwargs.get("type_")
        if not expected_type or not column:
            return None
        observed_type = _fetch_warehouse_column_type(
            engine, dialect_name, table_name, column, cached_column_types=cached_column_types
        )
        if observed_type is None:
            return {
                "success": False,
                "result": {
                    "element_count": 0,
                    "unexpected_count": 1,
                    "details": {
                        "error": f"Could not resolve warehouse type for column {column!r}.",
                        "column": column,
                        "expected_type": expected_type,
                    },
                },
            }
        success = _warehouse_types_compatible(observed_type, str(expected_type))
        logger.info(
            "[Native SQL] %s on %r: observed=%s expected=%s success=%s",
            expectation,
            column,
            observed_type,
            expected_type,
            success,
        )
        return _type_validation_result(
            success=success,
            expected_type=str(expected_type),
            observed_type=observed_type,
            column=column,
        )
    elif expectation == "expect_column_values_to_be_in_type_list":
        type_list = kwargs.get("type_list") or []
        if not type_list or not column:
            return None
        observed_type = _fetch_warehouse_column_type(
            engine, dialect_name, table_name, column, cached_column_types=cached_column_types
        )
        if observed_type is None:
            return {
                "success": False,
                "result": {
                    "element_count": 0,
                    "unexpected_count": 1,
                    "details": {
                        "error": f"Could not resolve warehouse type for column {column!r}.",
                        "column": column,
                        "type_list": type_list,
                    },
                },
            }
        success = any(_warehouse_types_compatible(observed_type, str(t)) for t in type_list)
        logger.info(
            "[Native SQL] %s on %r: observed=%s allowed=%s success=%s",
            expectation,
            column,
            observed_type,
            type_list,
            success,
        )
        return _type_validation_result(
            success=success,
            expected_type=", ".join(str(t) for t in type_list),
            observed_type=observed_type,
            column=column,
        )
    elif expectation == "expect_column_to_exist":
        if not column:
            return None
        col_names = cached_column_names or _fetch_warehouse_column_names(
            engine, dialect_name, table_name
        )
        if col_names is None:
            return _column_existence_validation_result(success=False, column=column)
        physical = _resolve_physical_column_name(col_names, column)
        success = physical is not None
        logger.info(
            "[Native SQL] %s on %r: physical=%r success=%s (DESCRIBE TABLE only — no row scan)",
            expectation,
            column,
            physical,
            success,
        )
        return _column_existence_validation_result(
            success=success,
            column=column,
            physical_column=physical,
        )
    else:
        return None  # Unsupported expectation — fall back to GX

    native_sql = f"SELECT {count_total} AS element_count, ({count_unexpected}) AS unexpected_count FROM ({base}) AS _counts"
    with engine.connect() as conn:
        _record_warehouse_sql_execute()
        row = conn.execute(sa_text(native_sql)).fetchone()
        element_count = int(row[0]) if row else 0
        unexpected_count = int(row[1]) if row else 0

    if mostly < 1.0:
        success = ((element_count - unexpected_count) / max(element_count, 1)) >= mostly
    else:
        success = unexpected_count == 0

    logger.info(
        f"[Native SQL] {expectation} on '{col}': total={element_count}, "
        f"unexpected={unexpected_count}, success={success}"
    )
    return {
        "success": success,
        "result": {
            "element_count": element_count,
            "unexpected_count": unexpected_count,
            "unexpected_percent": round((unexpected_count / max(element_count, 1)) * 100, 4),
        },
    }


def _resolve_effective_columns(rule: RuleConfig, kwargs: dict[str, Any]) -> list[str]:
    """Resolve target column(s) from rule fields and/or legacy kwargs storage."""
    cols: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            cols.append(text)

    if rule.columns:
        for col in rule.columns:
            _add(col)
    if rule.column:
        _add(rule.column)

    kw_cols = kwargs.get("columns")
    if isinstance(kw_cols, list):
        for col in kw_cols:
            _add(col)
    elif isinstance(kw_cols, str):
        _add(kw_cols)

    _add(kwargs.get("column"))
    return cols


def _prepare_ge_column_kwargs(
    expectation: str,
    kwargs: dict[str, Any],
    *,
    column: str | None = None,
) -> None:
    """
    Great Expectations 1.x column expectations require `column` (singular).
    Strip `columns` (plural) which causes Pydantic validation errors.
    """
    if expectation not in _SINGLE_COLUMN_EXPECTATIONS:
        return
    if column:
        kwargs.pop("columns", None)
        kwargs["column"] = column
    elif kwargs.get("column"):
        kwargs.pop("columns", None)
    elif kwargs.get("columns") and isinstance(kwargs["columns"], list) and len(kwargs["columns"]) == 1:
        kwargs["column"] = str(kwargs["columns"][0])
        kwargs.pop("columns", None)


def _clean_expectation_kwargs(kwargs: dict[str, Any], *, expectation: str | None = None) -> None:
    """
    Remove empty/invalid/orchestration parameters before passing to GX.
    """
    kwargs.pop("scan_limit", None)

    if expectation in (
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
    ):
        for key in ("min_value", "max_value"):
            val = kwargs.get(key)
            if val is not None and not isinstance(val, (int, float)):
                try:
                    kwargs[key] = float(val)
                except (TypeError, ValueError):
                    pass

    # Remove empty strings for numeric or list parameters
    keys_to_clean = ["column", "value_set", "mostly", "threshold", "min_value", "max_value"]
    for key in keys_to_clean:
        val = kwargs.get(key)
        if val == "" or val == []:
            kwargs.pop(key, None)

    if "mostly" in kwargs:
        try:
            kwargs["mostly"] = float(kwargs["mostly"])
        except (ValueError, TypeError):
            kwargs.pop("mostly", None)

    # row_condition and condition_parser should be stripped if empty
    row_cond = kwargs.get("row_condition")
    if row_cond is not None and (not isinstance(row_cond, str) or not row_cond.strip()):
        kwargs.pop("row_condition", None)
        kwargs.pop("condition_parser", None)

    # Remove None values for keys that GX expects to be absent rather than None
    for key in list(kwargs.keys()):
        if kwargs[key] is None and key not in ("column", "columns"):
            kwargs.pop(key, None)


def _execute_single_column_expectation(
    rule: RuleConfig,
    batch: Any,
    expectation: str,
    kwargs: dict[str, Any],
    dataset: Any,
) -> _RuleExecutionOutcome:
    """Run one GE expectation call and return outcome."""
    fn = getattr(dataset, expectation, None)
    if not callable(fn):
        return _RuleExecutionOutcome(
            status="ERROR",
            details={"error": f"Expectation '{expectation}' not found.", "expectation": expectation},
            unexpected_count=None,
            total_count=None,
        )

    # Sanitize, auto-correct column casing and parameter types
    _clean_expectation_kwargs(kwargs, expectation=expectation)
    _normalize_expectation_columns(dataset, kwargs)
    _normalize_expectation_parameters(dataset, expectation, kwargs)

    try:
        # GX Core 1.9+ deprecates string row_condition/condition_parser; suppress. Also result_format at Validator-level warning (we don't use Checkpoints).
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                category=DeprecationWarning,
                message=r".*(condition_parser|row_condition).*deprecated.*",
            )
            warnings.filterwarnings(
                "ignore",
                category=UserWarning,
                message=r".*result_format.*Validator-level.*",
            )
            ge_result = fn(**kwargs)
    except (KeyError, Exception) as e:
        err_msg = str(e)
        details_out: dict[str, Any] = {"error": err_msg, "exception": repr(e), "traceback": traceback.format_exc()}
        
        # Handle KeyError (missing column) with a helpful hint
        type_hint = _ge_execution_error_hint(expectation, e, kwargs, rule)
        if type_hint:
            details_out["hint"] = type_hint
        elif isinstance(e, KeyError) or "Column" in err_msg or "Key" in err_msg:
            missing_key = str(e).strip("'")
            # Try to find available columns for a better error message
            available_cols: list[str] = []
            if hasattr(dataset, "columns"):
                available_cols = list(dataset.columns)
            elif hasattr(dataset, "get_table_columns"):
                try:
                    available_cols = dataset.get_table_columns()
                except Exception:
                    pass
            
            if available_cols:
                details_out["available_columns"] = available_cols
                # Check for case-insensitive match
                matches = [c for c in available_cols if c.upper() == missing_key.upper()]
                if matches:
                    details_out["hint"] = f"Column '{missing_key}' not found, but similar column(s) exist: {', '.join(matches)}. Note that column names are case-sensitive."
                else:
                    details_out["hint"] = f"Column '{missing_key}' not found in the dataset. Available columns: {', '.join(available_cols[:20])}{'...' if len(available_cols) > 20 else ''}"
            else:
                 details_out["hint"] = f"Column '{missing_key}' was not found in the dataset. Verify the column exists in the table and capitalization matches."

        # "invalid syntax" when evaluating row_condition usually means SQL-like expression was used with pandas parser
        if "invalid syntax" in err_msg.lower() and kwargs.get("row_condition"):
            parser = kwargs.get("condition_parser") or "pandas"
            if parser == "pandas":
                details_out["hint"] = (
                    "Row condition must use pandas query syntax (Python-like), not SQL. "
                    "Examples: col > 0, status == 'active', (col_a > 1) & (col_b.isna()). "
                    "Avoid SQL functions like current_date(); use Python instead (e.g. pd.Timestamp.now().date())."
                )
            else:
                details_out["hint"] = (
                    "Row condition failed to parse. For great_expectations__experimental__ parser, "
                    "use SQL-like column references and operators supported by your dialect."
                )
        return _RuleExecutionOutcome(
            status="ERROR",
            details=details_out,
            unexpected_count=None,
            total_count=None,
        )
    if not isinstance(ge_result, dict):
        return _RuleExecutionOutcome(
            status="ERROR",
            details={"error": "Unexpected GE return type.", "type": str(type(ge_result))},
            unexpected_count=None,
            total_count=None,
        )
    success = bool(ge_result.get("success"))
    unexp, total = _extract_counts(ge_result, expectation)
    outcome = _RuleExecutionOutcome(
        status=_status_from_success(success),
        details=ge_result,
        unexpected_count=unexp,
        total_count=total,
    )
    return outcome


def _preflight_expectation_config(
    expectation: str,
    kwargs: dict[str, Any],
    rule: RuleConfig,
) -> _RuleExecutionOutcome | None:
    """Validate rule configuration before warehouse/GE execution."""
    if expectation == "expect_select_column_values_to_be_unique_within_record":
        col_list = kwargs.get("column_list") or rule.columns or kwargs.get("columns") or []
        if not isinstance(col_list, list):
            col_list = [col_list] if col_list else []
        col_list = [str(c).strip() for c in col_list if c is not None and str(c).strip()]
        if len(col_list) < 2:
            return _RuleExecutionOutcome(
                status="ERROR",
                details={
                    "error": (
                        "expect_select_column_values_to_be_unique_within_record requires "
                        "at least two columns in column_list."
                    ),
                    "hint": (
                        "This expectation checks that values are unique across multiple columns "
                        "within the same row (e.g. USER_ID and USER_ID_STR must differ on each row). "
                        "To ensure a single column has no duplicate values across rows, use "
                        "expect_column_values_to_be_unique ('Column values unique') instead."
                    ),
                    "column_list": col_list,
                    "expectation": expectation,
                },
                unexpected_count=None,
                total_count=None,
            )
    return None


def _spark_result_to_outcome(result: SparkRuleExecutionResult) -> _RuleExecutionOutcome:
    return _RuleExecutionOutcome(
        status=result.status,
        details=result.details,
        unexpected_count=result.unexpected_count,
        total_count=result.total_count,
        actual_value=result.actual_value,
    )


def _execute_rule_with_routing(
    rule: RuleConfig,
    sql_batch: Any,
    table_config: TableConfig,
    spark_ctx: SparkRunContext | None,
    *,
    execution_context: Any | None = None,
    table_routing: TableSparkRoutingDecision | None = None,
) -> _RuleExecutionOutcome:
    """Route rule to Spark (Phase 2b allowlist) or SQL; fallback to SQL on Spark failure."""
    settings = get_settings()
    compute_available = spark_ctx.is_compute_available() if spark_ctx is not None else False
    routing_active = table_routing.spark_routing_active if table_routing is not None else None
    route = resolve_execution_route(
        rule,
        table_config,
        settings=settings,
        spark_compute_available=compute_available if spark_ctx is not None else None,
        table_spark_routing_active=routing_active,
    )

    if route != ExecutionRoute.spark or spark_ctx is None:
        outcome = _execute_rule_with_ge(rule, sql_batch, execution_context=execution_context)
        if isinstance(outcome.details, dict):
            outcome = replace(
                outcome,
                details={
                    **outcome.details,
                    "execution_route": "sql",
                    **routing_debug_info(
                        rule,
                        table_config,
                        settings=settings,
                        spark_compute_available=compute_available,
                        table_spark_routing_active=routing_active,
                        table_routing=table_routing,
                    ),
                },
            )
        return outcome

    try:
        spark_result = execute_spark_rule(
            rule,
            spark_ctx,
            execution_context=execution_context,
            settings=settings,
        )
    except Exception as exc:
        if is_system_level_failure(exc):
            raise
        logger.warning(
            "[DQ_SPARK] rule %s (%s) raised during Spark execution: %s",
            rule.rule_id,
            rule.expectation,
            exc,
            exc_info=True,
        )
        spark_result = SparkRuleExecutionResult(
            status="ERROR",
            details={
                "error": f"Spark execution failed: {exc}",
                "exception": repr(exc),
                "execution_route": "spark",
                "expectation": rule.expectation,
            },
            unexpected_count=None,
            total_count=None,
        )

    if spark_result.status != "ERROR":
        return _spark_result_to_outcome(spark_result)

    spark_error_msg = (spark_result.details or {}).get("error") or "Spark execution error"
    logger.warning(
        "[DQ_SPARK] rule %s (%s) failed on Spark: %s",
        rule.rule_id,
        rule.expectation,
        spark_error_msg,
    )

    if not should_fallback_to_sql(settings=settings, spark_error=RuntimeError(spark_error_msg)):
        return _spark_result_to_outcome(spark_result)

    logger.info(
        "[DQ_SPARK] falling back to SQL for rule %s (%s)",
        rule.rule_id,
        rule.expectation,
    )
    try:
        sql_outcome = _execute_rule_with_ge(rule, sql_batch, execution_context=execution_context)
    except Exception as sql_exc:
        if is_system_level_failure(sql_exc):
            raise
        logger.warning(
            "[DQ_SPARK] SQL fallback failed for rule %s (%s): %s",
            rule.rule_id,
            rule.expectation,
            sql_exc,
            exc_info=True,
        )
        return _RuleExecutionOutcome(
            status="ERROR",
            details={
                "error": "Spark and SQL fallback both failed.",
                "spark_error": spark_error_msg,
                "sql_error": str(sql_exc),
                "execution_route": "spark_fallback_sql",
                "expectation": rule.expectation,
            },
            unexpected_count=None,
            total_count=None,
        )

    merged_details = dict(sql_outcome.details or {})
    merged_details["execution_route"] = "spark_fallback_sql"
    merged_details["spark_error"] = spark_error_msg
    merged_details["spark_timings"] = safe_spark_timings(spark_ctx)
    return replace(sql_outcome, details=merged_details)


def _execute_rule_with_ge(
    rule: RuleConfig,
    batch: Any,
    *,
    execution_context: Any | None = None,
) -> _RuleExecutionOutcome:

    """
    Execute a single rule using Great Expectations, when available.
    QueryExpectations is handled separately (custom SQL, not a GE expectation).

    When rule has "columns" (list) and the expectation is single-column, runs the
    expectation once per column and aggregates (FAIL if any fail, sums unexpected/total counts).
    """

    expectation = rule.expectation
    kwargs = dict(rule.kwargs or {})

    _resolve_dynamic_expectation_kwargs(kwargs, execution_context)

    # Resolve dynamic partition placeholders in row_condition
    row_cond = kwargs.get("row_condition")
    if row_cond and "{{" in row_cond:
        try:
            resolved = _resolve_row_condition_placeholders(row_cond, batch)
            if resolved != row_cond:
                kwargs["row_condition"] = resolved
        except Exception as e:
            logger.warning(f"Placeholder resolution failed for rule {rule.rule_id}: {e}")

    # GX 1.x / Pydantic V2 is very strict. Table-level expectations MUST NOT have column/columns/row_condition.
    is_table_level_expectation = expectation.startswith("expect_table_")

    # Strip scan_limit from GX kwargs as it's an orchestration parameter used by the engine
    kwargs.pop("scan_limit", None)

    # Custom SQL / query-based rule — not a GE expectation
    if expectation == "QueryExpectations":
        return _execute_query_expectation(rule, batch, execution_context=execution_context)

    # Promote column/columns from rule into kwargs
    if rule.column is not None and "column" not in kwargs:
        kwargs["column"] = rule.column
    if rule.columns is not None and "columns" not in kwargs:
        kwargs["columns"] = rule.columns

    # For table-level expectations, we strip column/columns immediately to avoid Pydantic validation errors.
    # We will also strip row_condition LATER (after push-down attempts).
    if is_table_level_expectation:
        kwargs.pop("column", None)
        kwargs.pop("columns", None)

    # Some expectations use non-standard parameter names; translate them
    # expect_select_column_values_to_be_unique_within_record uses 'column_list' instead of 'columns'
    if expectation == "expect_select_column_values_to_be_unique_within_record":
        if "columns" in kwargs:
            kwargs["column_list"] = kwargs.pop("columns")
        elif rule.columns is not None:
            kwargs["column_list"] = rule.columns

    preflight = _preflight_expectation_config(expectation, kwargs, rule)
    if preflight is not None:
        return preflight

    # Multi-column expansion: run once per column and aggregate (for single-column expectations)
    effective_columns = _resolve_effective_columns(rule, kwargs)
    columns_list: list[str] | None = None
    if effective_columns and expectation in _SINGLE_COLUMN_EXPECTATIONS:
        columns_list = effective_columns
    elif rule.column and expectation in _SINGLE_COLUMN_EXPECTATIONS:
        columns_list = [rule.column]

    # Legacy dataset execution path (best-effort).
    try:
        dataset = None
        pandas_fallback_error: str | None = None
        
        # Performance Policy: For heavyweight warehouses, we should NOT pull data into memory.
        is_heavyweight_warehouse = False

        # Spark: batch may hold a Spark DataFrame
        if hasattr(batch, "dataframe") and getattr(batch, "dataframe") is not None:
            try:
                from great_expectations.dataset import SparkDFDataset  # type: ignore
            except Exception:
                SparkDFDataset = None  # type: ignore

            if SparkDFDataset is not None:  # type: ignore[truthy-bool]
                df = getattr(batch, "dataframe")
                # Optimization: Push-down row_condition into Spark filter if present
                row_cond = kwargs.get("row_condition")
                if row_cond and isinstance(row_cond, str) and row_cond.strip():
                    try:
                        # Spark natively supports filtering by a SQL-like string
                        df = df.filter(row_cond)
                        # Remove from kwargs so GE doesn't try to re-apply it (often fails in GE Spark dataset)
                        kwargs.pop("row_condition", None)
                        kwargs.pop("condition_parser", None)
                        logger.info(f"Pushed down row_condition into Spark filter for rule {rule.rule_id}: {row_cond}")
                    except Exception as e:
                        logger.debug(f"Failed to push down row_condition to Spark: {e}")
                dataset = SparkDFDataset(df)

        # SQLAlchemy: batch may carry a SQLAlchemy URL + query
        if dataset is None and hasattr(batch, "sqlalchemy_url") and getattr(batch, "sqlalchemy_url"):
            sqlalchemy_url = getattr(batch, "sqlalchemy_url")
            query = getattr(batch, "query", None)
            params = getattr(batch, "params", None) or {}

            try:
                from sqlalchemy import create_engine, text  # type: ignore
            except Exception:
                create_engine = None  # type: ignore
                text = None  # type: ignore

            if create_engine is not None and query:
                # Optimization: Push-down row_condition into SQL if present
                row_cond = kwargs.get("row_condition")
                final_query = query
                pushed_down = False
                
                # Only push down if it's a simple SQL-like condition (string)
                if row_cond and isinstance(row_cond, str) and row_cond.strip():
                    try:
                        final_query = _inject_row_condition_to_sql(query, row_cond)
                        pushed_down = True
                        logger.info(f"Pushed down row_condition into SQL for rule {rule.rule_id}: {row_cond}")
                    except Exception as e:
                        logger.debug(f"Failed to push down row_condition: {e}")

                shared_engine = getattr(batch, "shared_engine", None)
                owns_engine = shared_engine is None
                if shared_engine is not None:
                    engine = shared_engine
                else:
                    engine = create_engine(
                        sqlalchemy_url,
                        pool_pre_ping=True,
                        connect_args=getattr(batch, "connect_args", None) or {},
                        **(getattr(batch, "create_engine_kwargs", None) or {}),
                    )

                try:
                    dialect_name = engine.dialect.name.lower()
                    is_heavyweight_warehouse = any(
                        d in dialect_name for d in ["databricks", "snowflake", "bigquery", "athena", "clickhouse", "postgres"]
                    )
                    
                    # For enterprise warehouses, we ENFORCE native execution. 
                    # SqlAlchemyDataset calculates counts/stats in the DB, avoiding data ingress.
                    try:
                        # TRIAGE: Try Native SQL translation FIRST for heavyweight warehouses or DQX native checks
                        if (
                            is_heavyweight_warehouse or expectation in EXTENDED_NATIVE_SQL_EXPECTATIONS
                        ) and expectation in _SUPPORTED_NATIVE_SQL_EXPECTATIONS:
                            try:
                                logger.info(f"[Native SQL] Attempting native translation for {expectation} on {dialect_name}")
                                res = _execute_expectation_via_native_sql(
                                    engine=engine,
                                    expectation=expectation,
                                    column=(
                                        (columns_list[0] if columns_list else None)
                                        or kwargs.get("column")
                                        or rule.column
                                        or (rule.columns[0] if rule.columns else None)
                                    ),
                                    base_query=final_query,
                                    kwargs=kwargs,
                                    table_name=getattr(batch, "table_name", None),
                                    dialect_name=dialect_name,
                                    cached_column_names=(
                                        list(getattr(batch, "physical_columns", None) or [])
                                        or None
                                    ),
                                    cached_column_types=(
                                        dict(getattr(batch, "physical_column_types", None) or {})
                                        or None
                                    ),
                                )
                                if res:
                                    dataset = _ValidatorResultMock(res)
                                    logger.info(f"[Native SQL] {expectation} executed natively successfully.")
                            except Exception as e:
                                logger.warning(f"Native SQL bridge failed for {expectation}: {e}")

                        if dataset is None:
                            try:
                                import great_expectations as ge  # noqa: F401
                            except Exception as e:
                                return _RuleExecutionOutcome(
                                    status="ERROR",
                                    details={
                                        "error": "Great Expectations is not installed/available.",
                                        "exception": repr(e),
                                    },
                                    unexpected_count=None,
                                    total_count=None,
                                )
                            # 1. Try legacy GX v0.x SqlAlchemyDataset
                            try:
                                from great_expectations.dataset import SqlAlchemyDataset  # type: ignore
                                dataset = SqlAlchemyDataset(engine=engine, custom_sql=final_query)  # type: ignore
                            except Exception as e:
                                logger.debug(f"Legacy SqlAlchemyDataset failed for '{dialect_name}': {e}")
                            
                            # 2. Try modern GX v1.x (Modern/Fluent) if legacy failed or is missing
                            if dataset is None:
                                dataset, err = _sql_to_ge_v1_validator_wrapper(
                                    engine, 
                                    final_query, 
                                    connect_args=getattr(batch, "connect_args", None) or {},
                                    create_engine_kwargs=getattr(batch, "create_engine_kwargs", None) or {}
                                )
                                if err:
                                    logger.debug(f"Modern SQL validator failed for '{dialect_name}': {err}")
                                    if not pandas_fallback_error:
                                        pandas_fallback_error = f"Modern GX fallback also failed: {err}"
                        
                        if dataset is not None:
                            logger.info(f"Using native execution for dialect '{dialect_name}' (Heavyweight={is_heavyweight_warehouse})")
                            if pushed_down:
                                kwargs.pop("row_condition", None)
                                kwargs.pop("condition_parser", None)
                    except Exception as e:
                        # Log error but don't stop yet if we have a lightweight fallback
                        msg = f"Native SQL initialization failed for {dialect_name}: {e}"
                        logger.warning(msg)
                        if is_heavyweight_warehouse:
                            pandas_fallback_error = msg

                    # Fallback to Pandas ONLY for lightweight sources (SQLite, local files, etc.).
                    # CRITICAL: For heavyweight warehouses, we BLOCK the pullback entirely to protect backend performance.
                    if dataset is None:
                        if is_heavyweight_warehouse:
                            logger.error(f"Blocking Pandas pullback for enterprise warehouse '{dialect_name}'. Native execution is mandatory.")
                            if not pandas_fallback_error:
                                pandas_fallback_error = f"Native warehouse execution is required for '{dialect_name}' but initialization failed. Pandas fallback is disabled for enterprise-scale data."
                        else:
                            # Lightweight fallback for local dev or tiny databases
                            dataset, pandas_fallback_error = _sql_batch_to_pandas_dataset(engine, final_query, params)
                            if dataset is not None:
                                logger.info(f"Falling back to Pandas execution for lightweight source (Dialect: {dialect_name})")
                                if pushed_down:
                                    kwargs.pop("row_condition", None)
                                    kwargs.pop("condition_parser", None)

                finally:
                    if owns_engine:
                        try:
                            engine.dispose()
                        except Exception:
                            pass

        if dataset is None:
            details = {
                "error": "Unable to construct a Great Expectations dataset/validator for this batch.",
                "hint": "Native warehouse execution is required but failed. Check connection credentials and table exists.",
            }
            if pandas_fallback_error:
                details["initialization_error"] = pandas_fallback_error
                # If we have a specific error message, promote it to the main error field
                if "failed" in pandas_fallback_error.lower() or "error" in pandas_fallback_error.lower():
                    details["error"] = f"GE Initialization Error: {pandas_fallback_error}"
            return _RuleExecutionOutcome(status="ERROR", details=details, unexpected_count=None, total_count=None)

        # When row_condition is set, default condition_parser from dataset type if missing or "__default__"
        _ensure_condition_parser(kwargs, dataset)

        # GE 1.x Validator does not support string row_condition (expects Condition objects); strip it so the rule runs on all rows
        row_condition_skipped_msg: str | None = None
        if type(dataset).__name__ == "_ValidatorWrapper" and kwargs.get("row_condition"):
            kwargs.pop("row_condition", None)
            kwargs.pop("condition_parser", None)
            row_condition_skipped_msg = (
                "Row condition was not applied (string row_condition is not supported in this engine; run used all rows)."
            )

        # Multi-column: run once per column and aggregate
        if columns_list and len(columns_list) > 1:
            outcomes: list[_RuleExecutionOutcome] = []
            for col in columns_list:
                k = {key: val for key, val in kwargs.items() if key != "columns"}
                k["column"] = col
                _prepare_ge_column_kwargs(expectation, k, column=col)
                outcomes.append(_execute_single_column_expectation(rule, batch, expectation, k, dataset))
            # Aggregate: FAIL if any failed, sum unexpected_count and total_count
            any_fail = any(o.status == "FAIL" for o in outcomes)
            any_error = any(o.status == "ERROR" for o in outcomes)
            total_unexp = sum((o.unexpected_count or 0) for o in outcomes)
            total_elems = sum((o.total_count or 0) for o in outcomes)
            if any_error:
                status = "ERROR"
            elif any_fail:
                status = "FAIL"
            else:
                status = "PASS"
            per_column_list: list[dict[str, Any]] = []
            first_error_message: str | None = None
            for col, o in zip(columns_list, outcomes):
                entry: dict[str, Any] = {
                    "column": col,
                    "status": o.status,
                    "unexpected_count": o.unexpected_count,
                    "total_count": o.total_count,
                }
                if o.status == "ERROR" and isinstance(o.details, dict):
                    err = o.details.get("error") or o.details.get("exception")
                    if err:
                        entry["error"] = str(err)
                        if first_error_message is None:
                            first_error_message = str(err)
                per_column_list.append(entry)
            details_agg: dict[str, Any] = {
                "per_column": per_column_list,
                "unexpected_count": total_unexp,
                "element_count": total_elems,
            }
            if first_error_message:
                details_agg["error"] = first_error_message
            if row_condition_skipped_msg:
                details_agg["row_condition_skipped"] = row_condition_skipped_msg
            details_agg["success"] = status == "PASS"
            details_agg["result"] = {
                "unexpected_count": total_unexp,
                "element_count": total_elems,
            }
            outcome = _RuleExecutionOutcome(
                status=status,
                details=details_agg,
                unexpected_count=total_unexp if total_unexp else None,
                total_count=total_elems if total_elems else None,
            )
            return outcome

        # Single column or native "columns" expectation: run once
        if columns_list and len(columns_list) == 1:
            kwargs = {k: v for k, v in kwargs.items() if k != "columns"}
            kwargs["column"] = columns_list[0]
        elif expectation in _SINGLE_COLUMN_EXPECTATIONS:
            _prepare_ge_column_kwargs(expectation, kwargs)

        fn = getattr(dataset, expectation, None)
        if not callable(fn):
            details = {"error": f"Expectation '{expectation}' not found on dataset.", "expectation": expectation}
            return _RuleExecutionOutcome(status="ERROR", details=details, unexpected_count=None, total_count=None)

        # Sanitize, auto-correct column casing and parameter types
        _clean_expectation_kwargs(kwargs, expectation=expectation)
        _normalize_expectation_columns(dataset, kwargs)
        _normalize_expectation_parameters(dataset, expectation, kwargs)

        for bound_key in ("min_value", "max_value"):
            val = kwargs.get(bound_key)
            if isinstance(val, str) and val.strip():
                details = {
                    "error": (
                        f"Parameter {bound_key}={val!r} is not executable by Great Expectations. "
                        "Use a number or allowlisted date token (current_date, current_date-7, current_date+1)."
                    ),
                    "expectation": expectation,
                    "hint": "Re-save this rule from KPI AI after backend update, or edit kwargs in the rule editor.",
                }
                return _RuleExecutionOutcome(status="ERROR", details=details, unexpected_count=None, total_count=None)

        # GX 1.x TableExpectations strictly forbid these; strip them before the final call
        if is_table_level_expectation:
            kwargs.pop("row_condition", None)
            kwargs.pop("condition_parser", None)
        # GX Core 1.9+ deprecates string row_condition/condition_parser; suppress. Also result_format at Validator-level warning.
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                category=DeprecationWarning,
                message=r".*(condition_parser|row_condition).*deprecated.*",
            )
            warnings.filterwarnings(
                "ignore",
                category=UserWarning,
                message=r".*result_format.*Validator-level.*",
            )
            ge_result = fn(**kwargs)
        if not isinstance(ge_result, dict):
            details = {"error": "Unexpected Great Expectations return type.", "type": str(type(ge_result))}
            return _RuleExecutionOutcome(status="ERROR", details=details, unexpected_count=None, total_count=None)

        success = bool(ge_result.get("success"))
        details = dict(ge_result)
        if row_condition_skipped_msg:
            details["row_condition_skipped"] = row_condition_skipped_msg
        unexpected_count, total_count = _extract_counts(details, expectation)
        actual_value = _extract_actual_value(details)

        if actual_value:
            details.update(actual_value)

        if rule.column:
            details["column"] = rule.column
        elif rule.columns:
            details["columns"] = list(rule.columns)

        outcome = _RuleExecutionOutcome(
            status=_status_from_success(success),
            details=details,
            unexpected_count=unexpected_count,
            total_count=total_count,
            actual_value=actual_value,
        )
        return outcome
    except Exception as e:
        err_msg = str(e)
        details_out: dict[str, Any] = {
            "error": f"Exception while executing expectation '{expectation}'.",
            "exception": str(e),
            "traceback": traceback.format_exc(),
        }

        # Handle column-related errors with a helpful hint (listing available columns)
        type_hint = _ge_execution_error_hint(expectation, e, kwargs, rule)
        if type_hint:
            details_out["hint"] = type_hint
        elif (
            not type_hint
            and "column_list must contain at least two" not in err_msg.lower()
            and "at least two columns" not in err_msg.lower()
            and (isinstance(e, KeyError) or "Column" in err_msg or "Key" in err_msg or "MetricResolutionError" in type(e).__name__)
        ):
            # Strip extra GX error wrapping if present
            missing_key = err_msg.replace("MetricResolutionError:", "").strip().strip("'")
            if not missing_key or missing_key == err_msg or len(missing_key) > 100:
                 # Fallback if we can't cleanly extract the key
                 resolved = _resolve_effective_columns(rule, kwargs)
                 missing_key = (
                     rule.column
                     or (rule.columns[0] if rule.columns else None)
                     or (resolved[0] if resolved else None)
                     or "The specified column"
                 )

            # Aggressively look for available columns
            available_cols: list[str] = []
            
            # 1. Direct columns attr (PandasDataset or our Wrapper)
            if hasattr(dataset, "columns") and dataset.columns:
                available_cols = list(dataset.columns)
            
            # 2. Underlying validator's data
            if not available_cols and hasattr(dataset, "_validator"):
                v = dataset._validator
                batch = getattr(v, "active_batch", None)
                if batch and hasattr(batch, "data") and batch.data is not None:
                    if hasattr(batch.data, "columns"):
                        available_cols = list(batch.data.columns)
                    elif hasattr(batch.data, "dataframe") and hasattr(batch.data.dataframe, "columns"):
                        available_cols = list(batch.data.dataframe.columns)
            
            # 3. get_table_columns fallback
            if not available_cols:
                for obj in [dataset, getattr(dataset, "_validator", None)]:
                    if obj and hasattr(obj, "get_table_columns") and callable(obj.get_table_columns):
                        try:
                            available_cols = obj.get_table_columns()
                            if available_cols: break
                        except Exception:
                            pass
            
            if available_cols:
                details_out["available_columns"] = available_cols
                # Check for case-insensitive match
                matches = [c for c in available_cols if c.upper() == missing_key.upper()]
                if matches:
                    details_out["hint"] = f"Column '{missing_key}' not found, but similar column(s) exist: {', '.join(matches)}. Note that column names are case-sensitive."
                else:
                    details_out["hint"] = f"Column '{missing_key}' not found in the dataset. Available columns: {', '.join(available_cols[:20])}{'...' if len(available_cols) > 20 else ''}"
            else:
                 details_out["hint"] = f"Column '{missing_key}' was not found in the dataset. Verify the column exists in the table and capitalization matches."

        return _RuleExecutionOutcome(status="ERROR", details=details_out, unexpected_count=None, total_count=None)


def _normalize_rule_result(rule: RuleConfig, outcome: _RuleExecutionOutcome, explanation: str | None = None) -> RuleResult:
    # Inject severity into details if missing, so UI dashboards (which expect it there) work
    details = dict(outcome.details or {})
    if "severity" not in details:
        details["severity"] = getattr(rule.severity, "value", str(rule.severity))
    
    if (
        "sql" not in details
        and rule.expectation
        in ("expect_column_values_to_match_custom_sql", "expect_table_row_count_to_match_custom_sql", "QueryExpectations")
        and rule.kwargs
    ):
        sql = rule.kwargs.get("sql") or rule.kwargs.get("query")
        if sql:
            details["sql"] = sql

    return RuleResult(
        rule_id=rule.rule_id,
        status=outcome.status,  # type: ignore[arg-type] 
        expectation=rule.expectation,
        severity=getattr(rule.severity, "value", str(rule.severity)),
        unexpected_count=outcome.unexpected_count,
        total_count=outcome.total_count,
        actual_value=outcome.actual_value,
        details=details,
        explanation=explanation,
    )


def _filter_rules(cfg_rules: Iterable[RuleConfig], rules_subset: list[str] | None) -> list[RuleConfig]:
    enabled_rules = [
        r
        for r in cfg_rules
        if r.enabled and str(getattr(r, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() not in {"DISABLED", "DEPRECATED"}
    ]
    if not rules_subset:
        return [
            r
            for r in enabled_rules
            if str(getattr(r, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() == "ACTIVE"
        ]
    subset = set(rules_subset)
    return [r for r in enabled_rules if r.rule_id in subset]


def _compute_dq_score(rules: list[RuleConfig], results: list[RuleResult]) -> float:
    if not rules:
        return 100.0

    weights: dict[str, float] = {r.rule_id: float(r.weight or 0.0) for r in rules}
    total_weight = sum(weights.values())
    if total_weight <= 0:
        return 100.0

    passed_weight = 0.0
    for rr in results:
        if rr.status == "PASS":
            passed_weight += weights.get(rr.rule_id, 0.0)

    return max(0.0, min(100.0, (passed_weight / total_weight) * 100.0))


def _persist_rule_metadata(
    cfg: TableConfig, results: list[RuleResult], execution_ts: datetime
) -> None:
    """Backward-compatible alias for config metadata persistence."""
    persist_rule_metadata(cfg, results, execution_ts)


def _rule_exec_result_payload(result: RuleExecutionResult) -> dict[str, Any]:
    return {
        "execution_id": str(result.execution_id),
        "datasource": result.datasource,
        "table_name": result.table_name,
        "connection_id": result.connection_id,
        "rule_id": result.rule_id,
        "expectation": result.expectation,
        "status": result.status,
        "expected_value": result.expected_value,
        "actual_value": result.actual_value,
        "unexpected_count": result.unexpected_count,
        "total_count": result.total_count,
        "execution_ts": result.execution_ts.isoformat() if result.execution_ts else None,
        "execution_duration_ms": result.execution_duration_ms,
        "sample_failed_rows_uri": result.sample_failed_rows_uri,
        "details_json": result.details_json,
        "explanation": result.explanation,
    }


def flush_deferred_table_run_persistence(deferred: list[dict[str, Any]]) -> None:
    """Persist history + rule_results deferred from fast manual runs."""
    if not deferred:
        return
    try:
        from app.services.config_store import load_table_config

        first = deferred[0].get("result") or {}
        cfg = load_table_config(
            DatasourceType(str(first.get("datasource") or "databricks")),
            str(first.get("table_name") or ""),
            connection_id=first.get("connection_id"),
        )
        if cfg is None:
            logger.warning("Deferred persist skipped: table config not found")
            return
        bundle = legacy_deferred_to_bundle(deferred, table_config=cfg, execution_request=None)  # type: ignore[arg-type]
        flush_deferred_bundle(bundle, include_table_run=True, include_metadata=True)
    except Exception as e:
        logger.warning("Deferred bundle persist failed, falling back to inline: %s", e)
        from app.services.history_store import save_history_entry
        from app.services.results.rule_results_store import save_rule_result

        for item in deferred:
            try:
                hist = RuleRunHistoryEntry.model_validate(item["history"])
                save_history_entry(hist)
            except Exception as ex:
                logger.warning("Deferred history persist failed: %s", ex)
            try:
                payload = item["result"]
                exec_ts = payload.get("execution_ts")
                if isinstance(exec_ts, str):
                    exec_ts = datetime.fromisoformat(exec_ts.replace("Z", "+00:00"))
                save_rule_result(
                    RuleExecutionResult(
                        execution_id=payload["execution_id"],
                        datasource=payload["datasource"],
                        table_name=payload["table_name"],
                        connection_id=payload.get("connection_id"),
                        rule_id=payload["rule_id"],
                        expectation=payload["expectation"],
                        status=payload["status"],
                        expected_value=payload.get("expected_value"),
                        actual_value=payload.get("actual_value"),
                        unexpected_count=payload.get("unexpected_count"),
                        total_count=payload.get("total_count"),
                        execution_ts=exec_ts or _utc_now(),
                        execution_duration_ms=payload.get("execution_duration_ms"),
                        sample_failed_rows_uri=payload.get("sample_failed_rows_uri"),
                        details_json=payload.get("details_json"),
                        explanation=payload.get("explanation"),
                    )
                )
            except Exception as ex:
                logger.warning("Deferred rule result persist failed: %s", ex)


def run_table_checks(execution_request: ExecutionRequest) -> TableRunResult:
    """
    Run DQ checks for a table using the configured execution engine + Great Expectations.
    Always runs on the real table (no in-memory/synthetic data): batch is prepared from
    the table config (SQL query or Spark) and expectations run against that data.
    """

    settings = get_settings()
    config_load_started = time.perf_counter()

    # IMPORTANT: load config with connection_id to prevent cross-connection rule loss.
    cfg = load_table_config(
        execution_request.datasource,
        execution_request.table_name,
        connection_id=getattr(execution_request, "connection_id", None),
    )
    config_load_ms = (time.perf_counter() - config_load_started) * 1000.0

    if cfg is None:
        raise ValueError(
            f"No TableConfig found for datasource={execution_request.datasource.value} table={execution_request.table_name}"
        )

    exec_date = execution_request.date or date.today()
    run_mode = getattr(execution_request.run_mode, "value", execution_request.run_mode)

    from app.services.dynamic_rule_sql.execution_context import build_execution_context

    table_exec_context = build_execution_context(
        execution_request=execution_request,
        settings=settings,
        datasource=execution_request.datasource,
    )

    rules_to_run = _filter_rules(cfg.rules, execution_request.rules_subset)

    execution_id = uuid4()
    execution_ts = _utc_now()
    run_started = time.time()
    is_fast_manual = (
        str(run_mode) == RunMode.manual.value
        and execution_request.rules_subset is not None
        and len(execution_request.rules_subset) == 1
    )
    skip_running_history = bool(getattr(settings, "dq_skip_running_history", False))
    metrics_collector: ExecutionMetricsCollector | None = None
    metrics_token = None
    if getattr(settings, "dq_exec_metrics_enabled", True):
        from app.providers.databricks.warehouse_telemetry import WarehouseTelemetry

        WarehouseTelemetry.reset()
        WarehouseTelemetry.reset_global()
        metrics_collector = ExecutionMetricsCollector(
            execution_id=execution_id,
            table_name=execution_request.table_name,
            connection_id=getattr(execution_request, "connection_id", None),
            rule_count=len(rules_to_run),
            run_mode=str(run_mode),
            is_fast_manual=is_fast_manual,
        )
        metrics_collector.set_config_load_ms(config_load_ms)
        metrics_token = bind_metrics_collector(metrics_collector)
        metrics_collector.start_prepare()

    spark_ctx: SparkRunContext | None = None
    table_routing: TableSparkRoutingDecision | None = None
    # Prepare batch once per table run.
    try:
        connection_id = getattr(execution_request, "connection_id", None)
        engine = create_execution_engine(cfg, connection_id=connection_id)
        batch = engine.prepare_batch(cfg, exec_date=exec_date, run_mode=str(run_mode))
        
        # --- PHYSICAL CASING BINDING ---
        # Correct user/AI column casing against warehouse metadata (case-sensitive on Databricks).
        # Always run — including single-rule manual runs — to avoid KeyError on e.g. type vs TYPE.
        physical_columns: list[str] = []
        physical_column_types: dict[str, str] = {}
        if hasattr(engine, "get_column_metadata"):
            try:
                physical_columns, physical_column_types = engine.get_column_metadata(batch)
                if physical_columns:
                    logger.info(
                        "Retrieved %s physical columns for casing binding (fast_manual=%s).",
                        len(physical_columns),
                        is_fast_manual,
                    )
            except Exception as e:
                logger.debug("Failed to retrieve physical column metadata for binding: %s", e)
        elif hasattr(engine, "get_columns"):
            try:
                physical_columns = engine.get_columns(batch) or []
                if physical_columns:
                    logger.info(
                        "Retrieved %s physical columns for casing binding (fast_manual=%s).",
                        len(physical_columns),
                        is_fast_manual,
                    )
            except Exception as e:
                logger.debug("Failed to retrieve physical columns for binding: %s", e)

        if physical_columns:
            rules_to_run = _bind_rules_to_physical_columns(rules_to_run, physical_columns)
            if hasattr(batch, "physical_columns"):
                batch = replace(
                    batch,
                    physical_columns=tuple(physical_columns),
                    physical_column_types=physical_column_types or None,
                )
        # -------------------------------

        if metrics_collector is not None:
            metrics_collector.end_prepare()
        # Table-level Spark routing policy (production auto-routing).
        from app.services.databricks.connect_session import get_connect_session_manager

        spark_compute_available = False
        if (
            getattr(settings, "dq_spark_execution_enabled", False)
            and cfg.datasource == DatasourceType.databricks
            and connection_id
        ):
            spark_compute_available = get_connect_session_manager().has_compute_config(connection_id)

        table_routing = resolve_table_spark_routing(
            datasource=cfg.datasource,
            rule_count=len(rules_to_run),
            settings=settings,
            connection_id=connection_id,
            spark_compute_available=spark_compute_available,
        )
        if metrics_collector is not None:
            metrics_collector.set_table_routing(
                execution_route=table_routing.execution_route,
                reason=table_routing.reason,
                total_rule_count=table_routing.total_rule_count,
            )

        if table_routing.spark_routing_active:
            spark_ctx = SparkRunContext(
                table_config=cfg,
                connection_id=connection_id,
                exec_date=exec_date,
                run_mode=str(run_mode),
                settings=settings,
            )
        # For single-rule / manual run, limit rows to avoid timeout on large tables (sample-based result).
        max_rows = getattr(execution_request, "max_rows", None)
        if max_rows is not None and max_rows > 0:
            if hasattr(batch, "query") and getattr(batch, "query", None):
                q = (batch.query or "").rstrip()
                if q and " LIMIT " not in q.upper():
                    batch = replace(batch, query=q + f" LIMIT {int(max_rows)}")
            elif hasattr(batch, "dataframe") and getattr(batch, "dataframe", None) is not None:
                # Spark DataFrame: add limit if not already applied
                try:
                    batch = replace(batch, dataframe=batch.dataframe.limit(int(max_rows)))
                except Exception: # noqa: BLE001
                    pass

        # --- GLOBAL METADATA Fallback ---
        # Fetch total rows once per table run to use as fallback for schema-only rules.
        # Skip on single-rule manual runs: native SQL expectations return element_count directly.
        total_rows = 0
        if not is_fast_manual and hasattr(engine, "get_total_count"):
            try:
                # Optimized metadata fetch (DESCRIBE/SHOW TABLES)
                total_rows = engine.get_total_count(batch) or 0
            except Exception as e:
                logger.debug(f"Failed to get fallback total count: {e}")
    except EngineWiringError as e:
        error_str = str(e)
        explanation = _generate_explanation("SKIPPED", None, None, error_str)
        # Mark all selected rules as SKIPPED
        results = [
            RuleResult(
                rule_id=r.rule_id,
                status="SKIPPED",  # type: ignore[arg-type]
                unexpected_count=None,
                total_count=None,
                details={"error": error_str},
                explanation=explanation,
            )
            for r in rules_to_run
        ]

        skipped_bundle = ExecutionBundle(
            execution_info=ExecutionInfo(
                execution_id=execution_id,
                execution_ts=execution_ts,
                datasource=cfg.datasource.value,
                table_name=cfg.table_name,
                connection_id=connection_id,
                run_mode=str(run_mode),
                run_as=execution_request.run_as or "system",
                skip_running_history=True,
            ),
            table_config=cfg,
            execution_request=execution_request,
        )
        for skipped_rule in rules_to_run:
            skipped_hist = RuleRunHistoryEntry(
                run_id=str(execution_id),
                rule_id=skipped_rule.rule_id,
                table_name=cfg.table_name,
                connection_id=connection_id,
                run_as=execution_request.run_as or "system",
                launch_type=LaunchType.SCHEDULER if run_mode == "scheduled" else LaunchType.MANUAL,
                status=HistoryStatus.SKIPPED,
                warehouse_type=cfg.datasource.value,
                expectation_type=skipped_rule.expectation,
                error_message=error_str,
                explanation=explanation,
                end_time=_utc_now(),
                duration_seconds=0.0,
            )
            skipped_bundle.record_final_event(skipped_hist)
            skipped_bundle.record_rule_result(
                RuleResult(
                    rule_id=skipped_rule.rule_id,
                    status="SKIPPED",  # type: ignore[arg-type]
                    unexpected_count=None,
                    total_count=None,
                    details={"error": error_str},
                    explanation=explanation,
                ),
                RuleExecutionResult(
                    execution_id=execution_id,
                    datasource=cfg.datasource.value,
                    table_name=cfg.table_name,
                    connection_id=connection_id,
                    rule_id=skipped_rule.rule_id,
                    expectation=skipped_rule.expectation,
                    status="SKIPPED",
                    details_json={"error": error_str},
                    execution_ts=execution_ts,
                    execution_duration_ms=0.0,
                    explanation=explanation,
                ),
            )

        skipped_result = TableRunResult(
            execution_id=execution_id,
            execution_ts=execution_ts,
            datasource=cfg.datasource.value,
            table_name=cfg.table_name,
            connection_id=connection_id,
            dq_score=0.0,
            rule_results=results,
            table_score=0.0,
            metric_scores={},
            severity_scores={},
            score_denominators={
                "total_weight": 0.0,
                "total_active_rules": 0,
                "weights_by_severity": {},
                "rules_by_metric_group": {},
            },
        )
        skipped_bundle.attach_table_run(skipped_result)
        try:
            PersistenceWriter().persist(skipped_bundle)
        except Exception as ex:
            logger.warning("Failed to bulk-persist skipped run artifacts: %s", ex)

        if metrics_collector is not None and getattr(settings, "dq_exec_metrics_enabled", True):
            logger.info("[DQ_METRICS] %s", metrics_collector.finish().to_json())
        if metrics_token is not None:
            reset_metrics_collector(metrics_token)

        return skipped_result

    results: list[RuleResult] = []
    datasource_str = cfg.datasource.value
    table_name_str = cfg.table_name
    deferred_persistence: list[dict[str, Any]] = []
    run_metrics_payload = None
    execution_bundle = ExecutionBundle(
        execution_info=ExecutionInfo(
            execution_id=execution_id,
            execution_ts=execution_ts,
            datasource=datasource_str,
            table_name=table_name_str,
            connection_id=connection_id,
            run_mode=str(run_mode),
            run_as=execution_request.run_as or "system",
            skip_running_history=skip_running_history,
        ),
        table_config=cfg,
        execution_request=execution_request,
    )
    from app.services.persistence.execution_lifecycle import ExecutionLifecycleState, transition

    execution_bundle.lifecycle_metadata = transition(
        None,
        state=ExecutionLifecycleState.RUNNING,
    )
    try:
        if metrics_collector is not None:
            metrics_collector.start_rules()
        run_as = execution_request.run_as or "system"
        launch_type = LaunchType.SCHEDULER if run_mode == "scheduled" else LaunchType.MANUAL

        for rule in rules_to_run:
            results_before = len(results)
            try:
                # 1. Initialize History Entry
                history_entry = RuleRunHistoryEntry(
                    run_id=str(execution_id),
                    rule_id=rule.rule_id,
                    table_name=table_name_str,
                    connection_id=connection_id,
                    run_as=run_as,
                    launch_type=launch_type,
                    status=HistoryStatus.RUNNING,
                    warehouse_type=datasource_str,
                    expectation_type=rule.expectation
                )
                if not is_fast_manual:
                    execution_bundle.record_running_event(history_entry)

                def _call():
                    return _execute_rule_with_routing(
                        rule,
                        batch,
                        cfg,
                        spark_ctx,
                        execution_context=table_exec_context,
                        table_routing=table_routing,
                    )

                start_ts = time.time()
                try:
                    outcome = _run_with_timeout(_call, timeout_s=DEFAULT_RULE_TIMEOUT_SECONDS)
                except concurrent.futures.TimeoutError:
                    outcome = _RuleExecutionOutcome(
                        status="ERROR",
                        details={
                            "error": "Rule execution timed out (best-effort timeout).",
                            "timeout_seconds": DEFAULT_RULE_TIMEOUT_SECONDS,
                            "hint": "The underlying work may still be running; implement true cancellation per engine.",
                        },
                        unexpected_count=None,
                        total_count=None,
                    )
                except Exception as e:
                    if is_system_level_failure(e):
                        raise
                    logger.warning(
                        "[DQ] rule %s (%s) execution failed: %s",
                        rule.rule_id,
                        rule.expectation,
                        e,
                        exc_info=True,
                    )
                    outcome = _RuleExecutionOutcome(
                        status="ERROR",
                        details={"error": "Rule execution failed.", "exception": str(e)},
                        unexpected_count=None,
                        total_count=None,
                    )
                duration_ms = (time.time() - start_ts) * 1000
                end_time = datetime.now(timezone.utc)

                if metrics_collector is not None and isinstance(outcome.details, dict):
                    rule_route = str(outcome.details.get("execution_route") or "sql")
                    metrics_collector.record_rule_execution(rule_route, duration_ms)
                    if (
                        rule_route == "spark"
                        and spark_ctx is not None
                        and metrics_collector.spark_session_ms == 0.0
                    ):
                        metrics_collector.set_spark_timings(
                            session_ms=spark_ctx.timings.session_ms,
                            dataframe_load_ms=spark_ctx.timings.dataframe_load_ms,
                        )

                outcome = _enrich_outcome_with_presentation(rule, outcome)
                presentation = (outcome.details or {}).get("result_presentation") or {}
                show_row_counts = bool(presentation.get("show_row_counts"))

                # 2. Map status for history
                h_status = HistoryStatus.SUCCESS if outcome.status == "PASS" else HistoryStatus.FAILED
                if outcome.status == "ERROR":
                    h_status = HistoryStatus.FAILED # User asked for Red (Failed) for failures

                # 3. Update History Entry
                effective_total = outcome.total_count if show_row_counts else None
                if effective_total is None and show_row_counts and total_rows > 0:
                    effective_total = total_rows

                history_entry.status = h_status
                history_entry.end_time = end_time
                history_entry.duration_seconds = duration_ms / 1000.0
                history_entry.rows_checked = effective_total
                history_entry.rows_failed = outcome.unexpected_count if show_row_counts else None
                history_entry.error_message = outcome.details.get("error") if outcome.status == "ERROR" else None

                if rule.kwargs:
                    t_val = rule.kwargs.get("value") or rule.kwargs.get("min_value") or rule.kwargs.get("max_value")
                    history_entry.threshold_value = str(t_val) if t_val is not None else None

                history_entry.explanation = presentation.get("explanation") or _generate_explanation(
                    outcome.status,
                    effective_total,
                    outcome.unexpected_count if show_row_counts else None,
                    history_entry.error_message,
                    rule=rule,
                    observed_value=(
                        outcome.details.get("observed_value")
                        if isinstance(outcome.details, dict)
                        else None
                    ),
                )

                rule_result = _normalize_rule_result(
                    rule,
                    outcome._replace(total_count=effective_total) if hasattr(outcome, "_replace") else replace(outcome, total_count=effective_total),
                    explanation=history_entry.explanation
                )
                rule_result = rule_result.model_copy(
                    update={"details": {**rule_result.details, "execution_duration_ms": duration_ms}}
                )
                results.append(rule_result)

                expected_value = dict(rule.kwargs or {})
                actual_value = _extract_actual_value(outcome.details)
                sample_uri: str | None = None
                failed_sample_rows: list[dict[str, Any]] | None = None
                if outcome.status == "FAIL" and settings.enable_s3_history and not is_fast_manual:
                    failed_sample_rows = _extract_unexpected_rows(outcome.details, limit=50)
                    if failed_sample_rows:
                        try:
                            sample_uri = get_results_store().write_failed_samples(
                                str(execution_id),
                                rule.rule_id,
                                failed_sample_rows,
                                env=settings.environment.value,
                                datasource=datasource_str,
                                table_name=table_name_str,
                                execution_ts=execution_ts,
                                connection_id=connection_id,
                                persist_delta=False,
                            )
                        except Exception as e:  # noqa: BLE001
                            logger.warning("Failed to write failed samples to cloud store: %s", e)

                rule_exec_result = RuleExecutionResult(
                    execution_id=execution_id,
                    datasource=datasource_str,
                    table_name=table_name_str,
                    connection_id=connection_id,
                    rule_id=rule.rule_id,
                    expectation=rule.expectation,
                    status=outcome.status,
                    expected_value=expected_value or None,
                    actual_value=actual_value,
                    unexpected_count=outcome.unexpected_count,
                    total_count=effective_total,
                    execution_ts=execution_ts,
                    execution_duration_ms=duration_ms,
                    explanation=history_entry.explanation,
                    sample_failed_rows_uri=sample_uri,
                    details_json=outcome.details,
                )
                execution_bundle.record_final_event(history_entry)
                execution_bundle.record_rule_result(rule_result, rule_exec_result)
                if failed_sample_rows:
                    execution_bundle.record_failed_samples(
                        FailedSampleBatch(
                            execution_id=str(execution_id),
                            rule_id=rule.rule_id,
                            table_name=table_name_str,
                            rows=failed_sample_rows,
                            artifact_uri=sample_uri,
                        )
                    )
                if is_fast_manual:
                    deferred_persistence.append({
                        "history": history_entry.model_dump(mode="json"),
                        "result": _rule_exec_result_payload(rule_exec_result),
                    })
            except Exception as exc:
                if is_system_level_failure(exc):
                    raise
                logger.exception(
                    "[DQ] Isolated failure processing rule %s (%s): %s",
                    rule.rule_id,
                    rule.expectation,
                    exc,
                )
                if len(results) == results_before:
                    error_msg = str(exc)
                    explanation = _generate_explanation("ERROR", None, None, error_msg)
                    fallback_result = RuleResult(
                        rule_id=rule.rule_id,
                        status="ERROR",  # type: ignore[arg-type]
                        unexpected_count=None,
                        total_count=None,
                        details={"error": error_msg, "expectation": rule.expectation},
                        explanation=explanation,
                    )
                    results.append(fallback_result)
                    try:
                        fallback_history = RuleRunHistoryEntry(
                            run_id=str(execution_id),
                            rule_id=rule.rule_id,
                            table_name=table_name_str,
                            connection_id=connection_id,
                            run_as=run_as,
                            launch_type=launch_type,
                            status=HistoryStatus.FAILED,
                            warehouse_type=datasource_str,
                            expectation_type=rule.expectation,
                            end_time=datetime.now(timezone.utc),
                            duration_seconds=0.0,
                            error_message=error_msg,
                            explanation=explanation,
                        )
                        execution_bundle.record_final_event(fallback_history)
                        execution_bundle.record_rule_result(
                            fallback_result,
                            RuleExecutionResult(
                                execution_id=execution_id,
                                datasource=datasource_str,
                                table_name=table_name_str,
                                connection_id=connection_id,
                                rule_id=rule.rule_id,
                                expectation=rule.expectation,
                                status="ERROR",
                                details_json=fallback_result.details,
                                execution_ts=execution_ts,
                                execution_duration_ms=0.0,
                                explanation=explanation,
                            ),
                        )
                    except Exception as record_exc:  # noqa: BLE001
                        logger.warning(
                            "Failed to record isolated error outcome for rule %s: %s",
                            rule.rule_id,
                            record_exc,
                        )

        if metrics_collector is not None:
            metrics_collector.end_rules()

        elapsed_s = time.time() - run_started

        from app.services.persistence.execution_lifecycle import PersistStatus, transition

        execution_bundle.lifecycle_metadata = transition(
            None,
            state=ExecutionLifecycleState.RULE_EXECUTION_COMPLETED,
            persist_status=PersistStatus.PENDING,
        )

        # Enterprise scoring: only ACTIVE + enabled rules; denominators for explainability
        score_fields = score_table_run(cfg, results, mode="rule_weighted")
        table_score = score_fields["table_score"]
        dq_score = table_score  # backward compat
        table_run_result = TableRunResult(
            execution_id=execution_id,
            execution_ts=execution_ts,
            datasource=cfg.datasource.value,
            table_name=cfg.table_name,
            connection_id=connection_id,
            dq_score=dq_score,
            rule_results=results,
            table_score=table_score,
            metric_scores=score_fields["metric_scores"],
            severity_scores=score_fields["severity_scores"],
            score_denominators=score_fields["score_denominators"],
            deferred_persistence=deferred_persistence if is_fast_manual and deferred_persistence else None,
            deferred_bundle=execution_bundle if is_fast_manual else None,
            execution_lifecycle_state=ExecutionLifecycleState.RULE_EXECUTION_COMPLETED.value,
            persist_status=PersistStatus.PENDING.value,
        )
        execution_bundle.attach_table_run(table_run_result)

        persist_async = bool(getattr(settings, "dq_persist_async", True)) and not is_fast_manual
        if not is_fast_manual:
            try:
                if not persist_async:
                    if metrics_collector is not None:
                        metrics_collector.start_persist()
                    execution_bundle.lifecycle_metadata = transition(
                        execution_bundle.lifecycle_metadata,
                        state=ExecutionLifecycleState.PERSISTING_RESULTS,
                        persist_status=PersistStatus.IN_PROGRESS,
                    )
                    execution_bundle.attach_table_run(table_run_result)
                    PersistenceWriter().persist(execution_bundle)
                    table_run_result = table_run_result.model_copy(
                        update={
                            "bulk_persist_completed": True,
                            "execution_lifecycle_state": ExecutionLifecycleState.COMPLETED.value,
                            "persist_status": PersistStatus.COMPLETED.value,
                        }
                    )
                    execution_bundle.lifecycle_metadata = transition(
                        execution_bundle.lifecycle_metadata,
                        state=ExecutionLifecycleState.COMPLETED,
                        persist_status=PersistStatus.COMPLETED,
                        persist_completed=True,
                    )
                    if metrics_collector is not None:
                        metrics_collector.increment_history_write(execution_bundle.history_write_count)
                        metrics_collector.increment_result_write(execution_bundle.result_write_count)
                        metrics_collector.end_persist()
                else:
                    execution_bundle.lifecycle_metadata = transition(
                        execution_bundle.lifecycle_metadata,
                        state=ExecutionLifecycleState.PERSISTING_RESULTS,
                        persist_status=PersistStatus.IN_PROGRESS,
                    )
                    table_run_result = table_run_result.model_copy(
                        update={
                            "execution_lifecycle_state": ExecutionLifecycleState.PERSISTING_RESULTS.value,
                            "persist_status": PersistStatus.IN_PROGRESS.value,
                        }
                    )
            except Exception as e:
                logger.warning("Bulk persistence failed for table run: %s", e)
                execution_bundle.lifecycle_metadata = transition(
                    execution_bundle.lifecycle_metadata,
                    state=ExecutionLifecycleState.FAILED,
                    persist_status=PersistStatus.FAILED,
                    persist_error=str(e),
                )
                table_run_result = table_run_result.model_copy(
                    update={
                        "execution_lifecycle_state": ExecutionLifecycleState.FAILED.value,
                        "persist_status": PersistStatus.FAILED.value,
                        "persist_error": str(e),
                    }
                )
                if metrics_collector is not None and metrics_collector._persist_start is not None:
                    metrics_collector.end_persist()

        performance_summary = None
        if metrics_collector is not None:
            run_metrics_payload = metrics_collector.finish()
            performance_summary = build_execution_performance_summary(
                run_metrics_payload,
                table_routing=table_routing,
            )
            performance_summary = enrich_execution_performance_summary(
                performance_summary,
                results,
                spark_execution_count=run_metrics_payload.spark_execution_count,
            )
        elif results:
            from app.domain.schemas import ExecutionPerformanceSummary
            from app.services.execution.fault_tolerance import summarize_rule_results

            status_data = summarize_rule_results(results)
            performance_summary = ExecutionPerformanceSummary(
                engine_used="unknown",
                execution_route="unknown",
                total_execution_ms=round(elapsed_s * 1000, 2),
                **status_data,
            )

        if performance_summary is not None:
            table_run_result = table_run_result.model_copy(
                update={"execution_performance": performance_summary}
            )
            execution_bundle.attach_table_run(table_run_result)

        if not is_fast_manual and persist_async:
            try:
                from app.services.persistence.persist_worker import enqueue_persist

                execution_bundle.attach_table_run(table_run_result)
                enqueue_persist(execution_bundle)
            except Exception as e:
                logger.warning("Async persistence enqueue failed: %s", e)
                execution_bundle.lifecycle_metadata = transition(
                    execution_bundle.lifecycle_metadata,
                    state=ExecutionLifecycleState.FAILED,
                    persist_status=PersistStatus.FAILED,
                    persist_error=str(e),
                )
                table_run_result = table_run_result.model_copy(
                    update={
                        "execution_lifecycle_state": ExecutionLifecycleState.FAILED.value,
                        "persist_status": PersistStatus.FAILED.value,
                        "persist_error": str(e),
                    }
                )
                execution_bundle.attach_table_run(table_run_result)

        try:
            from app.services.actions_engine import evaluate_post_run_actions

            failed_cnt = sum(
                1 for rr in results if str(rr.status) in ("FAIL", "ERROR", "RuleStatus.FAIL", "RuleStatus.ERROR")
            )
            error_cnt = sum(1 for rr in results if str(rr.status) in ("ERROR", "RuleStatus.ERROR"))
            unexp_total = sum((rr.unexpected_count or 0) for rr in results)
            evaluate_post_run_actions(
                datasource=cfg.datasource.value,
                table_name=cfg.table_name,
                metrics={
                    "dq_score": round(float(table_run_result.table_score or table_run_result.dq_score or 0.0), 2),
                    "failed_rules": failed_cnt,
                    "error_rules": error_cnt,
                    "total_rules": len(results),
                    "unexpected_rows": unexp_total,
                },
                raise_on_fail_pipeline=False,
            )
        except Exception as act_err:
            logger.debug("Post-run actions evaluation skipped: %s", act_err)
        logger.info(
            "run_table_checks finished table=%s rules=%d mode=%s fast_manual=%s elapsed_s=%.2f route=%s status=%s passed=%s failed=%s error=%s skipped=%s",
            cfg.table_name,
            len(rules_to_run),
            run_mode,
            is_fast_manual,
            elapsed_s,
            performance_summary.execution_route if performance_summary else "unknown",
            performance_summary.execution_status if performance_summary else "unknown",
            performance_summary.passed if performance_summary else 0,
            performance_summary.failed if performance_summary else 0,
            performance_summary.error if performance_summary else 0,
            performance_summary.skipped if performance_summary else 0,
        )

        return table_run_result
    finally:
        if metrics_collector is not None:
            if run_metrics_payload is None:
                run_metrics_payload = metrics_collector.finish()
            if getattr(settings, "dq_exec_metrics_enabled", True):
                logger.info("[DQ_METRICS] %s", run_metrics_payload.to_json())
            if metrics_token is not None:
                reset_metrics_collector(metrics_token)
        if not is_fast_manual:
            try:
                engine.close()
            except Exception:
                pass
        if spark_ctx is not None:
            try:
                spark_ctx.close()
            except Exception:
                pass

