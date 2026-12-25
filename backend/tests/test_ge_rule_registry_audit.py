"""Registry parity and validate-rule coverage for all GE expectations."""

from __future__ import annotations

import pytest

from app.api.routes_rules import ValidateRuleRequest, validate_rule
from app.core.dependencies import _demo_bypass_user
from app.data.ge_audit_matrix import FIXTURE, audit_cases, validate_request_payload
from app.services.rule_registry import _RULES_BY_ID, get_expectation_schema, list_supported_expectations

# Expectations whitelisted in our UI but absent from the installed GE build.
REGISTRY_ONLY_VALIDATION = {
    "expect_column_pair_values_A_to_be_greater_than_B",
    "expect_column_z_scores_to_be_less_than",
}


def _all_registry_ids() -> set[str]:
    return set(_RULES_BY_ID.keys())


def _audit_expectation_ids() -> set[str]:
    return {c["expectation"] for c in audit_cases()}


def test_audit_matrix_covers_all_registry_rules():
    registry = _all_registry_ids()
    audited = _audit_expectation_ids()
    missing = sorted(registry - audited)
    extra = sorted(audited - registry)
    assert not missing, f"Audit matrix missing rules: {missing}"
    assert not extra, f"Audit matrix has unknown rules: {extra}"
    assert len(audit_cases()) == len(registry) == 41


def test_registry_category_counts():
    supported = list_supported_expectations()
    total = sum(len(c["expectations"]) for c in supported)
    assert total == 41
    assert len(supported) == 6


@pytest.mark.parametrize("case", audit_cases(), ids=lambda c: c["id"])
def test_validate_rule_accepts_audit_case(case):
    payload = validate_request_payload(case)
    body = ValidateRuleRequest(**payload)
    user = _demo_bypass_user()
    result = validate_rule(body, current_user=user)
    if result["valid"]:
        return
    if case["expectation"] in REGISTRY_ONLY_VALIDATION:
        schema = get_expectation_schema(case["expectation"])
        assert schema.get("ok") is True, f"Registry schema missing for {case['expectation']}"
        return
    assert result["valid"] is True, (
        f"{case['expectation']} ({case['id']}): errors={result.get('errors')} "
        f"warnings={result.get('warnings')}"
    )


def test_fixture_table_reference():
    assert FIXTURE["table"].endswith("bad_customer_transactions_1500")
    assert len(FIXTURE["columns"]) == 5


def test_bind_rules_to_physical_columns():
    from app.domain.models import RuleConfig, Severity
    from app.services.dq_runner import _bind_rules_to_physical_columns

    rule = RuleConfig(
        rule_id="R-test",
        expectation="expect_column_values_to_be_of_type",
        column="type",
        kwargs={"type_": "STRING"},
        severity=Severity.LOW,
    )
    bound = _bind_rules_to_physical_columns([rule], ["TYPE", "USER_ID"])
    assert bound[0].column == "TYPE"
    assert bound[0].kwargs["type_"] == "STRING"


def test_warehouse_types_compatible():
    from app.services.dq_runner import _warehouse_types_compatible

    assert _warehouse_types_compatible("double", "FLOAT") is True
    assert _warehouse_types_compatible("bigint", "INTEGER") is True
    assert _warehouse_types_compatible("string", "STRING") is True
    assert _warehouse_types_compatible("bigint", "FLOAT") is False
