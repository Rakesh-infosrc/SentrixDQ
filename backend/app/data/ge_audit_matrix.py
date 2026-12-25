"""Great Expectations audit matrix — one executable case per supported UI rule.

Used by ``tests/test_ge_rule_registry_audit.py`` and ``scripts/ge_rule_audit.py``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

FIXTURE: dict[str, Any] = {
    "datasource": "databricks",
    "table": "workspace.dqx_test1.bad_customer_transactions_1500",
    "connection_id": "5402b4d3-7e6e-48fc-8138-eaad53fcec90",
    "columns": [
        "customer_id",
        "email",
        "age",
        "transaction_amount",
        "payment_method",
    ],
    "row_count": 1500,
    "payment_methods": [
        "credit_card",
        "debit_card",
        "upi",
        "net_banking",
        "cash",
    ],
}

C = FIXTURE["columns"]
PAY = FIXTURE["payment_methods"]


def _case(
    case_id: str,
    expectation: str,
    *,
    column: str | None = None,
    columns: list[str] | None = None,
    kwargs: dict[str, Any] | None = None,
    expected_result: str = "any",
    notes: str = "",
) -> dict[str, Any]:
    return {
        "id": case_id,
        "expectation": expectation,
        "column": column,
        "columns": columns,
        "kwargs": kwargs or {},
        "expected_result": expected_result,
        "must_not_error": True,
        "notes": notes,
    }


def audit_cases() -> list[dict[str, Any]]:
    """Return one audit case per UI-supported expectation (41 rules)."""
    return [
        # Completeness & Structure
        _case("not_null_customer_id", "expect_column_values_to_not_be_null", columns=[C[0]]),
        _case("null_email", "expect_column_values_to_be_null", columns=[C[1]]),
        _case(
            "non_null_proportion",
            "expect_column_proportion_of_non_null_values_to_be_between",
            column=C[0],
            kwargs={"min_value": 0.0, "max_value": 1.0},
        ),
        _case("column_exists", "expect_column_to_exist", kwargs={"column": C[0]}),
        _case(
            "table_col_count_between",
            "expect_table_column_count_to_be_between",
            kwargs={"min_value": 5, "max_value": 10},
        ),
        _case("table_col_count_equal", "expect_table_column_count_to_equal", kwargs={"value": 5}),
        _case(
            "columns_ordered",
            "expect_table_columns_to_match_ordered_list",
            kwargs={"column_list": list(C)},
        ),
        _case(
            "columns_set",
            "expect_table_columns_to_match_set",
            kwargs={"column_set": list(C)},
        ),
        # Uniqueness & Distinctness
        _case("unique_customer_id", "expect_column_values_to_be_unique", columns=[C[0]]),
        _case(
            "unique_within_record",
            "expect_select_column_values_to_be_unique_within_record",
            columns=[C[0], C[1]],
        ),
        _case(
            "distinct_in_set",
            "expect_column_distinct_values_to_be_in_set",
            column=C[4],
            kwargs={"value_set": PAY},
        ),
        _case(
            "distinct_contains",
            "expect_column_distinct_values_to_contain_set",
            column=C[4],
            kwargs={"value_set": [PAY[0]]},
        ),
        _case(
            "distinct_equals",
            "expect_column_distinct_values_to_equal_set",
            column=C[4],
            kwargs={"value_set": PAY},
            expected_result="any",
            notes="Strict set match; may FAIL on bad-data fixture.",
        ),
        _case(
            "unique_count_between",
            "expect_column_unique_value_count_to_be_between",
            column=C[4],
            kwargs={"min_value": 1, "max_value": 20},
        ),
        # Numeric & Distribution
        _case(
            "values_between_age",
            "expect_column_values_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 120},
        ),
        _case(
            "min_between",
            "expect_column_min_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 120},
        ),
        _case(
            "max_between",
            "expect_column_max_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 150},
        ),
        _case(
            "mean_between",
            "expect_column_mean_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 120},
        ),
        _case(
            "median_between",
            "expect_column_median_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 120},
        ),
        _case(
            "stdev_between",
            "expect_column_stdev_to_be_between",
            column=C[2],
            kwargs={"min_value": 0, "max_value": 100},
        ),
        _case(
            "sum_between",
            "expect_column_sum_to_be_between",
            column=C[3],
            kwargs={"min_value": 0, "max_value": 999_999_999},
        ),
        _case(
            "pair_gt",
            "expect_column_pair_values_A_to_be_greater_than_B",
            kwargs={"column_A": C[3], "column_B": C[2]},
            expected_result="any",
        ),
        _case(
            "z_scores",
            "expect_column_z_scores_to_be_less_than",
            column=C[2],
            kwargs={"threshold": 5},
        ),
        _case(
            "kl_divergence",
            "expect_column_kl_divergence_to_be_less_than",
            column=C[2],
            kwargs={
                "threshold": 1.0,
                "partition_object": {"values": [10, 20, 30, 40, 50], "weights": [0.2, 0.2, 0.2, 0.2, 0.2]},
            },
            expected_result="any",
            notes="Statistical rule; may ERROR if partition_object incompatible with data.",
        ),
        _case(
            "multicolumn_sum",
            "expect_multicolumn_sum_to_equal",
            columns=[C[2], C[3]],
            kwargs={"sum_total": 999_999},
            expected_result="any",
        ),
        # Validity / Type / Pattern
        _case(
            "in_set_payment",
            "expect_column_values_to_be_in_set",
            column=C[4],
            kwargs={"value_set": PAY},
        ),
        _case(
            "in_type_list",
            "expect_column_values_to_be_in_type_list",
            column=C[1],
            kwargs={"type_list": ["STRING"]},
        ),
        _case(
            "of_type_string",
            "expect_column_values_to_be_of_type",
            column=C[1],
            kwargs={"type_": "STRING"},
        ),
        _case(
            "length_between",
            "expect_column_value_lengths_to_be_between",
            column=C[1],
            kwargs={"min_value": 3, "max_value": 200},
        ),
        _case(
            "length_equal",
            "expect_column_value_lengths_to_equal",
            column=C[1],
            kwargs={"value": 10},
            expected_result="any",
        ),
        _case(
            "like_pattern",
            "expect_column_values_to_match_like_pattern",
            column=C[1],
            kwargs={"like_pattern": "%@%"},
        ),
        _case(
            "like_pattern_list",
            "expect_column_values_to_match_like_pattern_list",
            column=C[1],
            kwargs={"like_pattern_list": ["%@%.%", "%@%"]},
        ),
        _case(
            "regex_match",
            "expect_column_values_to_match_regex",
            columns=[C[1]],
            kwargs={"regex": r".+@.+\..+"},
        ),
        _case(
            "regex_match_list",
            "expect_column_values_to_match_regex_list",
            column=C[1],
            kwargs={"regex_list": [r".+@.+\..+", r".+@gmail\.com"]},
        ),
        _case(
            "not_like",
            "expect_column_values_to_not_match_like_pattern",
            column=C[1],
            kwargs={"like_pattern": "%INVALID%"},
        ),
        _case(
            "not_like_list",
            "expect_column_values_to_not_match_like_pattern_list",
            column=C[1],
            kwargs={"like_pattern_list": ["%INVALID%", "%NOMATCH%"]},
        ),
        _case(
            "not_regex",
            "expect_column_values_to_not_match_regex",
            column=C[1],
            kwargs={"regex": r"^INVALID$"},
        ),
        _case(
            "not_regex_list",
            "expect_column_values_to_not_match_regex_list",
            column=C[1],
            kwargs={"regex_list": [r"^INVALID$", r"^NOMATCH$"]},
        ),
        # Table / Volume
        _case(
            "row_count_between",
            "expect_table_row_count_to_be_between",
            kwargs={"min_value": 1000, "max_value": 2000},
        ),
        _case(
            "row_count_equal",
            "expect_table_row_count_to_equal",
            kwargs={"value": FIXTURE["row_count"]},
        ),
        _case(
            "query_expectations",
            "QueryExpectations",
            kwargs={
                "datasource": FIXTURE["datasource"],
                "sql": f"SELECT COUNT(*) AS cnt FROM {FIXTURE['table']} WHERE age >= 0",
            },
            expected_result="any",
            notes="Custom SQL; assertion configured via meta in UI.",
        ),
    ]


def validate_request_payload(case: dict[str, Any]) -> dict[str, Any]:
    """Build body for POST /api/tables/validate-rule."""
    payload: dict[str, Any] = {
        "expectation": case["expectation"],
        "kwargs": deepcopy(case.get("kwargs") or {}),
    }
    if case.get("column"):
        payload["column"] = case["column"]
    if case.get("columns"):
        payload["columns"] = case["columns"]
    # expect_column_to_exist stores column in kwargs only in matrix
    if case["expectation"] == "expect_column_to_exist" and "column" in payload["kwargs"]:
        payload["column"] = payload["kwargs"].pop("column")
    return payload


def rule_config_from_case(case: dict[str, Any]) -> dict[str, Any]:
    """Build RuleConfig-compatible dict for execution audit."""
    audit_rule_id = f"AUDIT-{case['id']}"
    kwargs = deepcopy(case.get("kwargs") or {})
    column = case.get("column")
    columns = case.get("columns")
    if case["expectation"] == "expect_column_to_exist" and not column:
        column = kwargs.pop("column", None)
    return {
        "rule_id": audit_rule_id,
        "rule_name": f"Audit {case['expectation']}",
        "expectation": case["expectation"],
        "category": "Audit",
        "column": column,
        "columns": columns,
        "kwargs": kwargs,
        "severity": "LOW",
        "weight": 1.0,
        "enabled": True,
    }
