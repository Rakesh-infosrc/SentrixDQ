"""Tests for schema-aware Suggest Rules matching."""
from app.services.suggest_rules_schema import (
    compare_schemas,
    filter_profile_columns,
    filter_rules_to_columns,
    json_safe_validation_errors,
    normalize_rule_payload_for_registry,
    rule_column_names,
    sanitize_suggest_rule_display,
)
from app.services.ai_rule_generator import ProfileResult
from app.domain.models import RuleConfig
from pydantic import ValidationError
import json


def test_compare_schemas_matched_and_missing():
    match = compare_schemas(
        ["customer_id", "email", "sales_amount"],
        ["customer_id", "email", "phone_number"],
    )
    assert set(match.matched_columns) == {"customer_id", "email"}
    assert set(match.missing_columns) == {"phone_number"}
    assert match.match_score == 2 / 3
    assert match.low_match_warning is False


def test_compare_schemas_low_match_warning():
    match = compare_schemas(
        ["a", "b"],
        ["a", "x", "y", "z"],
    )
    assert match.match_score == 0.25
    assert match.low_match_warning is True


def test_filter_profile_columns():
    profile = ProfileResult(
        row_count=10,
        columns={
            "email": {"null_pct": 0.0},
            "phone": {"null_pct": 0.0},
        },
    )
    filtered = filter_profile_columns(profile, ["email"])
    assert list(filtered.columns.keys()) == ["email"]


def test_filter_rules_to_columns():
    rules = [
        {"rule_id": "r1", "column": "email", "expectation": "expect_column_values_to_not_be_null"},
        {"rule_id": "r2", "column": "phone", "expectation": "expect_column_values_to_not_be_null"},
        {"rule_id": "r3", "expectation": "QueryExpectations"},
    ]
    kept, dropped = filter_rules_to_columns(rules, ["email"])
    assert len(kept) == 2
    assert dropped == ["phone"]
    assert all(r.get("schema_status") == "matched" for r in kept if r.get("column"))


def test_sanitize_suggest_rule_display():
    out = sanitize_suggest_rule_display(
        {
            "rule_id": "ai_not_null_email",
            "meta": {"generated_by": "ai_rule_generator"},
        }
    )
    assert out["rule_id"] == "suggest_not_null_email"
    assert out["meta"]["generated_by"] == "suggest_profiling"


def test_rule_column_names_multi():
    rule = {
        "columns": ["a", "b"],
        "kwargs": {"column_list": ["c"]},
    }
    assert set(rule_column_names(rule)) == {"a", "b", "c"}


def test_normalize_rule_payload_for_registry_multi_column():
    raw = {
        "rule_id": "R-1",
        "rule_name": "Multi",
        "expectation": "expect_column_values_to_not_be_null",
        "column": "region",
        "columns": ["region", "total_orders"],
        "kwargs": {},
        "severity": "MEDIUM",
        "schema_status": "matched",
        "status": "NEW",
        "parameters": {"mostly": 0.95},
    }
    norm = normalize_rule_payload_for_registry(raw)
    assert norm.get("column") is None
    assert norm["columns"] == ["region", "total_orders"]
    assert norm["kwargs"]["mostly"] == 0.95
    RuleConfig.model_validate({**norm, "rule_source": "suggest", "weight": 1, "enabled": True})


def test_json_safe_validation_errors_serializable():
    try:
        RuleConfig.model_validate(
            {
                "rule_id": "R-2",
                "rule_name": "bad",
                "expectation": "expect_column_to_exist",
                "column": "a",
                "columns": ["a", "b"],
                "severity": "MEDIUM",
            }
        )
    except ValidationError as exc:
        safe = json_safe_validation_errors(exc.errors())
        json.dumps(safe)
        assert safe[0]["msg"]
    else:
        raise AssertionError("expected validation error")
