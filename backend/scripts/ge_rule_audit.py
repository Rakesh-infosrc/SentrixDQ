"""Live Great Expectations rule audit harness.

Runs validation for every supported rule (fast, no warehouse) and optionally
executes each rule against the bad-data fixture table on Databricks.

Usage:
  cd backend
  python scripts/ge_rule_audit.py                    # validate only
  python scripts/ge_rule_audit.py --execute          # validate + run on warehouse
  python scripts/ge_rule_audit.py --execute --limit 500
  python scripts/ge_rule_audit.py --output docs/ge_rule_audit_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

load_dotenv(BACKEND_ROOT / ".env")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_validation_audit() -> list[dict]:
    from app.api.routes_rules import ValidateRuleRequest, validate_rule
    from app.core.dependencies import _demo_bypass_user
    from app.data.ge_audit_matrix import audit_cases, validate_request_payload
    from app.services.rule_registry import get_expectation_schema

    REGISTRY_ONLY = {
        "expect_column_pair_values_A_to_be_greater_than_B",
        "expect_column_z_scores_to_be_less_than",
    }

    user = _demo_bypass_user()
    rows: list[dict] = []
    for case in audit_cases():
        started = time.perf_counter()
        payload = validate_request_payload(case)
        body = ValidateRuleRequest(**payload)
        result = validate_rule(body, current_user=user)
        duration_ms = round((time.perf_counter() - started) * 1000, 1)

        valid = bool(result.get("valid"))
        if not valid and case["expectation"] in REGISTRY_ONLY:
            schema = get_expectation_schema(case["expectation"])
            valid = bool(schema.get("ok"))

        rows.append(
            {
                "phase": "validate",
                "case_id": case["id"],
                "expectation": case["expectation"],
                "valid": valid,
                "errors": result.get("errors") or [],
                "warnings": result.get("warnings") or [],
                "duration_ms": duration_ms,
                "status": "pass" if valid else "fail",
            }
        )
    return rows


def _run_execution_audit(limit: int | None) -> list[dict]:
    from app.data.ge_audit_matrix import FIXTURE, audit_cases, rule_config_from_case
    from app.domain.models import DatasourceType, RuleConfig, TableConfig
    from app.domain.schemas import ExecutionRequest, RunMode
    from app.services.config_store import load_table_config, save_table_config
    from app.services.dq_runner import run_table_checks

    ds = DatasourceType(FIXTURE["datasource"])
    table = FIXTURE["table"]
    connection_id = FIXTURE.get("connection_id")

    original = load_table_config(ds, table, connection_id=connection_id)
    if not original:
        raise RuntimeError(
            f"Table config not found for {table!r}. Register the table before running execution audit."
        )

    backup_rules = deepcopy(original.rules)
    rows: list[dict] = []

    try:
        for case in audit_cases():
            started = time.perf_counter()
            rule_dict = rule_config_from_case(case)
            rule = RuleConfig(**rule_dict)
            cfg = TableConfig(
                datasource=original.datasource,
                table_name=original.table_name,
                connection_id=connection_id or original.connection_id,
                rules=[rule],
                schedule=original.schedule,
                meta=original.meta or {},
            )
            save_table_config(cfg)

            req = ExecutionRequest(
                datasource=ds.value,
                table_name=table,
                rules_subset=[rule.rule_id],
                run_mode=RunMode.manual,
                connection_id=connection_id or original.connection_id,
                max_rows=limit,
            )

            row: dict = {
                "phase": "execute",
                "case_id": case["id"],
                "expectation": case["expectation"],
                "expected_result": case.get("expected_result", "any"),
                "must_not_error": case.get("must_not_error", True),
            }

            try:
                results = run_table_checks(req)
                rr = results.rule_results[0] if results.rule_results else None
                actual = rr.status.value if rr else "UNKNOWN"
                error = (rr.details or {}).get("error") if rr and rr.details else None
                duration_ms = round((time.perf_counter() - started) * 1000, 1)

                matched = True
                if case.get("must_not_error") and actual == "ERROR":
                    matched = False
                expected = case.get("expected_result", "any")
                if expected in ("PASS", "FAIL") and actual != expected:
                    matched = False

                row.update(
                    {
                        "actual_result": actual,
                        "error": error,
                        "duration_ms": duration_ms,
                        "status": "pass" if matched else "fail",
                    }
                )
            except Exception as exc:
                row.update(
                    {
                        "actual_result": "EXCEPTION",
                        "error": str(exc)[:1000],
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "status": "fail",
                    }
                )
            rows.append(row)
    finally:
        restored = TableConfig(
            datasource=original.datasource,
            table_name=original.table_name,
            connection_id=original.connection_id,
            rules=backup_rules,
            schedule=original.schedule,
            meta=original.meta or {},
        )
        save_table_config(restored)

    return rows


def _summarize(results: list[dict]) -> dict:
    total = len(results)
    passed = sum(1 for r in results if r.get("status") == "pass")
    failed = sum(1 for r in results if r.get("status") == "fail")
    phases = sorted({r.get("phase", "unknown") for r in results})
    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "phases": phases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Great Expectations rule audit harness")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run each rule against the bad-data fixture (requires Databricks connectivity)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max rows for warehouse execution",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(BACKEND_ROOT.parent / "docs" / "ge_rule_audit_report.json"),
        help="Path for JSON report",
    )
    args = parser.parse_args()

    report: dict = {
        "audit_started_at": _utc_now(),
        "matrix_version": "1.0",
        "fixture_table": os.getenv("GE_AUDIT_TABLE", "workspace.dqx_test1.bad_customer_transactions_1500"),
        "results": [],
    }

    validation_rows = _run_validation_audit()
    report["results"].extend(validation_rows)

    if args.execute:
        execution_rows = _run_execution_audit(args.limit)
        report["results"].extend(execution_rows)

    report["audit_finished_at"] = _utc_now()
    report["summary"] = _summarize(report["results"])

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"[ge_rule_audit] report written to {out_path}")
    print(f"[ge_rule_audit] summary: {report['summary']}")

    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
