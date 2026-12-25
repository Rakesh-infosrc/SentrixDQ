"""Great Expectations Spark validator factory (GE 1.18+ / Spark 4.x POC path)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SparkValidatorHandle:
    """GE runtime objects for one Spark DataFrame validation context."""

    validator: Any | None
    batch: Any | None
    api_path: str
    persist: bool

    def run_expectation(self, name: str, **kwargs: Any) -> Any:
        """Execute ``validator.expect_*`` or ``batch.validate`` fallback."""
        if self.validator is not None:
            method = getattr(self.validator, name)
            return method(**kwargs)
        if self.batch is not None:
            from app.services.execution.ge_spark_validator import expectation_class_for_name

            expectation = expectation_class_for_name(name, **kwargs)
            return self.batch.validate(expect=expectation)
        raise RuntimeError("SparkValidatorHandle has no validator or batch.")


def expectation_class_for_name(name: str, **kwargs: Any) -> Any:
    """Map legacy ``expect_*`` names to GE 1.x Expectation classes."""
    import great_expectations.expectations as gxe

    mapping: dict[str, type] = {
        "expect_column_to_exist": gxe.ExpectColumnToExist,
        "expect_column_values_to_not_be_null": gxe.ExpectColumnValuesToNotBeNull,
        "expect_column_values_to_be_null": gxe.ExpectColumnValuesToBeNull,
        "expect_column_values_to_be_unique": gxe.ExpectColumnValuesToBeUnique,
        "expect_table_row_count_to_be_between": gxe.ExpectTableRowCountToBeBetween,
        "expect_table_row_count_to_equal": gxe.ExpectTableRowCountToEqual,
        "expect_column_values_to_be_between": gxe.ExpectColumnValuesToBeBetween,
        "expect_column_values_to_be_in_set": gxe.ExpectColumnValuesToBeInSet,
        "expect_table_column_count_to_be_between": gxe.ExpectTableColumnCountToBeBetween,
        # Phase 2d — datatype, length, regex
        "expect_column_values_to_be_of_type": gxe.ExpectColumnValuesToBeOfType,
        "expect_column_values_to_be_in_type_list": gxe.ExpectColumnValuesToBeInTypeList,
        "expect_column_value_lengths_to_be_between": gxe.ExpectColumnValueLengthsToBeBetween,
        "expect_column_value_lengths_to_equal": gxe.ExpectColumnValueLengthsToEqual,
        "expect_column_values_to_match_regex": gxe.ExpectColumnValuesToMatchRegex,
        "expect_column_values_to_not_match_regex": gxe.ExpectColumnValuesToNotMatchRegex,
        "expect_column_values_to_match_regex_list": gxe.ExpectColumnValuesToMatchRegexList,
        "expect_column_values_to_not_match_regex_list": gxe.ExpectColumnValuesToNotMatchRegexList,
        # Phase 2e — LIKE, distinct-value, min/max aggregates
        "expect_column_values_to_match_like_pattern": gxe.ExpectColumnValuesToMatchLikePattern,
        "expect_column_values_to_match_like_pattern_list": gxe.ExpectColumnValuesToMatchLikePatternList,
        "expect_column_values_to_not_match_like_pattern": gxe.ExpectColumnValuesToNotMatchLikePattern,
        "expect_column_values_to_not_match_like_pattern_list": gxe.ExpectColumnValuesToNotMatchLikePatternList,
        "expect_column_distinct_values_to_be_in_set": gxe.ExpectColumnDistinctValuesToBeInSet,
        "expect_column_distinct_values_to_contain_set": gxe.ExpectColumnDistinctValuesToContainSet,
        "expect_column_distinct_values_to_equal_set": gxe.ExpectColumnDistinctValuesToEqualSet,
        "expect_column_unique_value_count_to_be_between": gxe.ExpectColumnUniqueValueCountToBeBetween,
        "expect_column_min_to_be_between": gxe.ExpectColumnMinToBeBetween,
        "expect_column_max_to_be_between": gxe.ExpectColumnMaxToBeBetween,
    }
    cls = mapping.get(name)
    if cls is None:
        raise ValueError(f"No GE 1.x expectation class mapped for {name!r}")
    return cls(**kwargs)


_SPARK_TYPE_ALIASES: dict[str, str] = {
    "string": "StringType",
    "varchar": "StringType",
    "text": "StringType",
    "char": "StringType",
    "double": "DoubleType",
    "float": "DoubleType",
    "real": "DoubleType",
    "long": "LongType",
    "bigint": "LongType",
    "int": "IntegerType",
    "integer": "IntegerType",
    "smallint": "ShortType",
    "tinyint": "ByteType",
    "boolean": "BooleanType",
    "bool": "BooleanType",
    "date": "DateType",
    "timestamp": "TimestampType",
    "datetime": "TimestampType",
    "decimal": "DecimalType",
    "numeric": "DecimalType",
}


def normalize_spark_type_name(type_token: str) -> str:
    """Map warehouse / GE shorthand types to PySpark ``*Type`` class names for GE Spark."""
    raw = str(type_token).strip()
    if raw.endswith("Type"):
        return raw
    key = raw.lower().split("(")[0].strip()
    return _SPARK_TYPE_ALIASES.get(key, raw)


def normalize_spark_type_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Normalize ``type_`` / ``type_list`` kwargs before Spark GE execution."""
    out = dict(kwargs)
    if out.get("type_") is not None:
        out["type_"] = normalize_spark_type_name(str(out["type_"]))
    type_list = out.get("type_list")
    if isinstance(type_list, list) and type_list:
        out["type_list"] = [normalize_spark_type_name(str(t)) for t in type_list]
    return out


def normalize_validation_result(raw: Any) -> dict[str, Any]:
    """Normalize GE validation result into legacy dict shape."""
    if isinstance(raw, dict):
        success = bool(raw.get("success"))
        meta = raw.get("result") or {}
    else:
        success = bool(getattr(raw, "success", False))
        meta = getattr(raw, "result", None)
        if meta is None and hasattr(raw, "to_json_dict"):
            try:
                meta = raw.to_json_dict().get("result") or {}
            except Exception:
                meta = {}
        if not isinstance(meta, dict):
            meta = {}
    return {
        "success": success,
        "result": meta,
    }


def build_spark_validator(
    dataframe: Any,
    *,
    persist: bool = False,
    suite_name: str = "dq_runtime_suite",
    asset_name: str = "dq_runtime_asset",
) -> SparkValidatorHandle:
    """
    Build a GE Spark validator using the validated POC approach.

    Order:
      1. ``get_context(ephemeral)`` → ``get_validator``
      2. ``Validator(data_context=..., SparkDFExecutionEngine(persist=...))``
      3. ``batch.validate(expect=...)`` fallback
    """
    import great_expectations as gx
    from great_expectations.core import ExpectationSuite
    from great_expectations.core.batch import Batch
    from great_expectations.execution_engine import SparkDFExecutionEngine
    from great_expectations.execution_engine.sparkdf_batch_data import SparkDFBatchData
    from great_expectations.validator.validator import Validator

    context = gx.get_context(mode="ephemeral")
    ds_name = f"dq_spark_{int(time.time() * 1000)}"
    batch_def_name = "whole_dataframe"

    batch_definition = (
        context.data_sources.add_spark(name=ds_name)
        .add_dataframe_asset(name=asset_name)
        .add_batch_definition_whole_dataframe(batch_def_name)
    )

    setup_errors: list[str] = []
    validator = None
    ge_batch = None
    api_path = ""

    try:
        validator = context.get_validator(
            batch_definition=batch_definition,
            batch_parameters={"dataframe": dataframe},
            expectation_suite_name=suite_name,
        )
        api_path = "get_context(ephemeral) -> get_validator -> expect_*"
    except Exception as exc:
        setup_errors.append(f"get_validator: {exc!r}")

    if validator is None:
        try:
            execution_engine = SparkDFExecutionEngine(persist=persist)
            batch_data = SparkDFBatchData(execution_engine=execution_engine, dataframe=dataframe)
            batch = Batch(data=batch_data)
            validator = Validator(
                execution_engine=execution_engine,
                data_context=context,
                expectation_suite=ExpectationSuite(name=suite_name),
                batches=[batch],
            )
            api_path = "get_context(ephemeral) -> Validator(data_context=...) -> expect_*"
        except Exception as exc:
            setup_errors.append(f"Validator+data_context: {exc!r}")

    if validator is None:
        ge_batch = batch_definition.get_batch(batch_parameters={"dataframe": dataframe})
        api_path = "get_context(ephemeral) -> batch.validate(expect=...)"

    if validator is None and ge_batch is None:
        raise RuntimeError(
            "Could not build GE Spark validator.\n" + "\n".join(setup_errors)
        )

    if setup_errors:
        logger.debug("GE Spark validator built with fallbacks: %s", setup_errors)

    return SparkValidatorHandle(
        validator=validator,
        batch=ge_batch,
        api_path=api_path,
        persist=persist,
    )


def apply_row_condition_filter(dataframe: Any, row_condition: str | None) -> Any:
    """Push down SQL-like row_condition into Spark ``filter`` when present."""
    if not row_condition or not isinstance(row_condition, str) or not row_condition.strip():
        return dataframe
    try:
        return dataframe.filter(row_condition.strip())
    except Exception as exc:
        logger.debug("Row condition Spark filter failed: %s", exc)
        return dataframe
