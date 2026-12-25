from __future__ import annotations

from app.domain.models import RuleConfig, Severity
from app.services.dq_runner import _preflight_expectation_config


def _rule(**kwargs) -> RuleConfig:
    base = {
        "rule_id": "R-28",
        "rule_name": "test",
        "expectation": "expect_select_column_values_to_be_unique_within_record",
        "category": "Uniqueness & Distinctness",
        "severity": Severity.MEDIUM,
        "weight": 1.0,
        "enabled": True,
        "lifecycle_status": "ACTIVE",
    }
    base.update(kwargs)
    return RuleConfig(**base)


def test_preflight_rejects_single_column_within_record():
    rule = _rule(columns=["USER_ID_STR"])
    outcome = _preflight_expectation_config(
        rule.expectation,
        {"column_list": ["USER_ID_STR"]},
        rule,
    )
    assert outcome is not None
    assert outcome.status == "ERROR"
    assert "at least two columns" in outcome.details["error"]
    assert "expect_column_values_to_be_unique" in outcome.details["hint"]


def test_preflight_allows_two_columns_within_record():
    rule = _rule(columns=["USER_ID", "USER_ID_STR"])
    outcome = _preflight_expectation_config(
        rule.expectation,
        {"column_list": ["USER_ID", "USER_ID_STR"]},
        rule,
    )
    assert outcome is None
