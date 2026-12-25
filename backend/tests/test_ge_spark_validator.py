"""Unit tests for GE Spark validator factory (Phase 2a)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.execution.ge_spark_validator import (
    SparkValidatorHandle,
    apply_row_condition_filter,
    build_spark_validator,
    normalize_validation_result,
)


def test_normalize_validation_result_dict():
    raw = {"success": True, "result": {"observed_value": 10}}
    out = normalize_validation_result(raw)
    assert out["success"] is True
    assert out["result"]["observed_value"] == 10


def test_normalize_validation_result_object():
    raw = MagicMock()
    raw.success = False
    raw.result = {"unexpected_count": 3}
    out = normalize_validation_result(raw)
    assert out["success"] is False
    assert out["result"]["unexpected_count"] == 3


def test_apply_row_condition_filter():
    df = MagicMock()
    filtered = MagicMock()
    df.filter.return_value = filtered
    out = apply_row_condition_filter(df, "TENANT = 'beam'")
    df.filter.assert_called_once_with("TENANT = 'beam'")
    assert out is filtered


def test_spark_validator_handle_runs_validator_method():
    validator = MagicMock()
    validator.expect_column_to_exist.return_value = {"success": True, "result": {}}
    handle = SparkValidatorHandle(validator=validator, batch=None, api_path="test", persist=False)
    raw = handle.run_expectation("expect_column_to_exist", column="TENANT")
    assert raw["success"] is True


@patch("app.services.execution.ge_spark_validator.expectation_class_for_name")
def test_spark_validator_handle_batch_fallback(mock_cls):
    batch = MagicMock()
    batch.validate.return_value = MagicMock(success=True, result={})
    mock_cls.return_value = MagicMock()
    handle = SparkValidatorHandle(validator=None, batch=batch, api_path="batch", persist=False)
    handle.run_expectation("expect_column_to_exist", column="TENANT")
    batch.validate.assert_called_once()


@patch("great_expectations.validator.validator.Validator")
@patch("great_expectations.execution_engine.SparkDFExecutionEngine")
@patch("great_expectations.get_context")
def test_build_spark_validator_path2(mock_get_context, _mock_engine, mock_validator_cls):
    context = MagicMock()
    mock_get_context.return_value = context
    context.get_validator.side_effect = RuntimeError("path1 fail")

    ds = MagicMock()
    context.data_sources.add_spark.return_value = ds
    asset = MagicMock()
    ds.add_dataframe_asset.return_value = asset
    asset.add_batch_definition_whole_dataframe.return_value = asset

    validator = MagicMock()
    mock_validator_cls.return_value = validator

    df = MagicMock()
    handle = build_spark_validator(df, persist=False)

    assert isinstance(handle, SparkValidatorHandle)
    assert handle.validator is validator
    assert "Validator" in handle.api_path
