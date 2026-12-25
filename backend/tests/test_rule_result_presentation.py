"""Tests for rule result presentation (understandable metrics per expectation type)."""
from __future__ import annotations

from app.services.rule_result_presentation import (
    build_result_presentation,
    classify_display_mode,
    extract_counts,
    is_warehouse_schema_validation,
    resolve_display_mode,
)


def test_extract_counts_proportion_does_not_use_observed_value_as_total():
    details = {
        "success": True,
        "expectation": "expect_column_proportion_of_non_null_values_to_be_between",
        "result": {
            "observed_value": 1.0,
            "element_count": 5000,
            "unexpected_count": 0,
        },
    }
    unexp, total = extract_counts(
        details, "expect_column_proportion_of_non_null_values_to_be_between"
    )
    assert unexp == 0
    assert total == 5000


def test_classify_proportion_mode():
    assert (
        classify_display_mode("expect_column_proportion_of_non_null_values_to_be_between")
        == "proportion"
    )
    assert classify_display_mode("expect_column_values_to_not_be_null") == "row_scan"
    assert classify_display_mode("expect_column_mean_to_be_between") == "aggregate"


def test_build_presentation_proportion_pass():
    pres = build_result_presentation(
        expectation="expect_column_proportion_of_non_null_values_to_be_between",
        status="PASS",
        kwargs={"min_value": 0.8, "max_value": 1.0},
        details={
            "result": {
                "observed_value": 1.0,
                "element_count": 5000,
                "unexpected_count": 0,
            }
        },
        unexpected_count=0,
        total_count=5000,
        column="USER_ID",
    )
    assert pres["display_mode"] == "proportion"
    assert pres["show_row_counts"] is False
    assert "100.00%" in pres["explanation"]
    assert "5,000" in pres["explanation"]
    assert "80.00%" in pres["explanation"]
    labels = [m["label"] for m in pres["metrics"]]
    assert "Non-null proportion" in labels
    assert "Values evaluated" in labels


def test_build_presentation_row_scan_fail():
    pres = build_result_presentation(
        expectation="expect_column_values_to_not_be_null",
        status="FAIL",
        kwargs={},
        details={"result": {"element_count": 100, "unexpected_count": 3}},
        unexpected_count=3,
        total_count=100,
        column="email",
    )
    assert pres["display_mode"] == "row_scan"
    assert pres["show_row_counts"] is True
    assert pres["rows_checked"] == 100
    assert pres["rows_failed"] == 3
    assert pres["rows_passed"] == 97
    assert "3 failed" in pres["explanation"]


def test_build_presentation_aggregate():
    pres = build_result_presentation(
        expectation="expect_column_mean_to_be_between",
        status="PASS",
        kwargs={"min_value": 10, "max_value": 20},
        details={"result": {"observed_value": 15.5, "element_count": 200}},
        unexpected_count=0,
        total_count=200,
        column="amount",
    )
    assert pres["display_mode"] == "aggregate"
    assert pres["show_row_counts"] is False
    assert "15.5" in pres["explanation"] or "15.5" in str(pres["metrics"])


def test_build_presentation_schema_column_exists():
    pres = build_result_presentation(
        expectation="expect_column_to_exist",
        status="PASS",
        kwargs={"column": "user_id"},
        details={},
        unexpected_count=None,
        total_count=None,
        column="user_id",
    )
    assert pres["display_mode"] == "schema"
    assert pres["show_row_counts"] is False
    assert pres["rows_checked"] is None
    assert "exists" in pres["explanation"].lower()


def test_extract_counts_warehouse_schema_type_rule_no_row_total():
    details = {
        "success": True,
        "result": {
            "unexpected_count": 0,
            "observed_value": "string",
            "details": {
                "validation_mode": "warehouse_schema",
                "column": "CHANNEL",
                "expected_type": "STRING",
                "observed_type": "string",
            },
        },
    }
    unexp, total = extract_counts(details, "expect_column_values_to_be_in_type_list")
    assert unexp == 0
    assert total is None
    assert is_warehouse_schema_validation("expect_column_values_to_be_in_type_list", details)


def test_build_presentation_column_type_schema_pass():
    pres = build_result_presentation(
        expectation="expect_column_values_to_be_in_type_list",
        status="PASS",
        kwargs={
            "type_list": ["STRING"],
            "row_condition": "TENANT != 'beam'",
            "condition_parser": "great_expectations__experimental__",
        },
        details={
            "success": True,
            "result": {
                "unexpected_count": 0,
                "observed_value": "string",
                "details": {
                    "validation_mode": "warehouse_schema",
                    "column": "CHANNEL",
                    "expected_type": "STRING",
                    "observed_type": "string",
                },
            },
        },
        unexpected_count=0,
        total_count=None,
        column="CHANNEL",
    )
    assert pres["display_mode"] == "column_type_schema"
    assert pres["show_row_counts"] is False
    assert pres["rows_checked"] is None
    assert pres["rows_failed"] is None
    assert "No data rows were scanned" in pres["explanation"]
    assert "Row filter was not applied" in pres["explanation"]
    assert "string" in pres["explanation"]
    labels = [m["label"] for m in pres["metrics"]]
    assert "Warehouse type" in labels
    assert "Expected type(s)" in labels
    assert "Rows checked" not in labels


def test_resolve_display_mode_column_type_schema():
    details = {
        "result": {
            "details": {"validation_mode": "warehouse_schema"},
        },
    }
    assert (
        resolve_display_mode("expect_column_values_to_be_in_type_list", details)
        == "column_type_schema"
    )


def test_build_presentation_row_scan_zero_rows_after_filter():
    pres = build_result_presentation(
        expectation="expect_column_values_to_not_be_null",
        status="PASS",
        kwargs={"row_condition": "TENANT != 'beam'"},
        details={"result": {"element_count": 0, "unexpected_count": 0}},
        unexpected_count=0,
        total_count=0,
        column="CHANNEL",
    )
    assert pres["display_mode"] == "row_scan"
    assert pres["rows_checked"] == 0
    assert "No rows matched the row filter" in pres["explanation"]
