#!/usr/bin/env python3
"""
Seed 12+ additional DQ rules on workspace.synthetic_data.user_session_summary.

Usage:
  cd backend
  python scripts/seed_user_session_summary_rules.py
  python scripts/seed_user_session_summary_rules.py --dry-run

After seeding (21 rules total), test Spark + parallel execution:
  python scripts/validate_performance_rollout.py --parallelism 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONNECTION_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE_NAME = "workspace.synthetic_data.user_session_summary"


def _qe(sql: str, *, operator: str = "equals", expected: str = "0") -> dict:
    return {
        "sql": sql.strip(),
        "assertion": {
            "operator": operator,
            "expectedValue": expected,
            "assertMode": "first_value",
        },
    }


NEW_RULES: list[dict] = [
    # --- Spark-friendly column / table rules (no row_condition) ---
    {
        "rule_id": "R-50",
        "rule_name": "SESSION ID Completeness",
        "expectation": "expect_column_values_to_not_be_null",
        "category": "Completeness & Structure",
        "column": "SESSION_ID",
        "kwargs": {},
    },
    {
        "rule_id": "R-51",
        "rule_name": "TENANT Completeness",
        "expectation": "expect_column_values_to_not_be_null",
        "category": "Completeness & Structure",
        "column": "TENANT",
        "kwargs": {},
    },
    {
        "rule_id": "R-52",
        "rule_name": "DEVICE CODE Column Exists",
        "expectation": "expect_column_to_exist",
        "category": "Completeness & Structure",
        "column": "DEVICE_CODE",
        "kwargs": {},
    },
    {
        "rule_id": "R-53",
        "rule_name": "Table Row Count Range",
        "expectation": "expect_table_row_count_to_be_between",
        "category": "Table / Volume",
        "column": None,
        "kwargs": {"min_value": 1000, "max_value": 5_000_000},
    },
    {
        "rule_id": "R-54",
        "rule_name": "CLICK EVENT FLAG Valid Set",
        "expectation": "expect_column_values_to_be_in_set",
        "category": "Validity / Type / Pattern",
        "column": "CLICK_EVENT_FLAG",
        "kwargs": {"value_set": ["0", "1"]},
    },
    {
        "rule_id": "R-55",
        "rule_name": "TENANT Allowed Values",
        "expectation": "expect_column_distinct_values_to_be_in_set",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id": "R-56",
        "rule_name": "SESSION ID Uniqueness",
        "expectation": "expect_column_values_to_be_unique",
        "category": "Uniqueness & Distinctness",
        "column": "SESSION_ID",
        "kwargs": {},
    },
    {
        "rule_id": "R-57",
        "rule_name": "Streaming Videos Flag Not Null",
        "expectation": "expect_column_values_to_not_be_null",
        "category": "Completeness & Structure",
        "column": "STREAMING_VIDEOS_FLAG",
        "kwargs": {},
    },
    {
        "rule_id": "R-58",
        "rule_name": "Session Duration Non-Negative",
        "expectation": "expect_column_values_to_be_between",
        "category": "Numeric & Distribution",
        "column": "SESSION_DURATION",
        "kwargs": {"min_value": 0, "max_value": 86400, "mostly": 1.0},
    },
    # --- QueryExpectations (always SQL; supports joins) ---
    {
        "rule_id": "R-60",
        "rule_name": "QE — Orphan Sessions vs search_session_summary",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_session_summary u
            LEFT JOIN workspace.synthetic_data.search_session_summary s
              ON u.SESSION_ID = s.SESSION_ID AND u.TENANT = s.TENANT
            WHERE s.SESSION_ID IS NULL
              AND u.TENANT = 'beam'
            """
        ),
    },
    {
        "rule_id": "R-61",
        "rule_name": "QE — Sessions Missing user_journey Record",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_session_summary u
            LEFT JOIN workspace.synthetic_data.user_journey_table j
              ON u.SESSION_ID = j.SESSION_ID AND u.TENANT = j.TENANT
            WHERE j.SESSION_ID IS NULL
              AND u.TENANT = 'beam'
            """
        ),
    },
    {
        "rule_id": "R-62",
        "rule_name": "QE — Duplicate SESSION_ID Rows",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM (
              SELECT SESSION_ID
              FROM workspace.synthetic_data.user_session_summary
              WHERE TENANT = 'beam'
              GROUP BY SESSION_ID
              HAVING COUNT(*) > 1
            ) d
            """
        ),
    },
    {
        "rule_id": "R-63",
        "rule_name": "QE — Beam Users With Video Activity",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS matching_users
            FROM (
              SELECT DISTINCT u.USER_ID
              FROM workspace.synthetic_data.user_session_summary u
              INNER JOIN workspace.synthetic_data.user_video_stream_split_hb v
                ON u.USER_ID = v.USER_ID AND u.TENANT = v.TENANT
              WHERE u.TENANT = 'beam'
            ) x
            """,
            operator="greater_than",
            expected="0",
        ),
    },
    {
        "rule_id": "R-64",
        "rule_name": "QE — Session vs Search Session Count Parity",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT ABS(
              (SELECT COUNT(DISTINCT SESSION_ID) FROM workspace.synthetic_data.user_session_summary WHERE TENANT = 'beam')
              -
              (SELECT COUNT(DISTINCT SESSION_ID) FROM workspace.synthetic_data.search_session_summary WHERE TENANT = 'beam')
            ) AS count_diff
            """,
            operator="less_than_or_equal",
            expected="50000",
        ),
    },
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.domain.models import DatasourceType, RuleConfig, Severity, TableConfig
    from app.services.config_store import load_table_config, save_table_config

    cfg = load_table_config(DatasourceType.databricks, TABLE_NAME, connection_id=CONNECTION_ID)
    if cfg is None:
        print(f"No config for {TABLE_NAME}")
        return 1

    existing_ids = {r.rule_id for r in cfg.rules}
    to_add: list[RuleConfig] = []
    for spec in NEW_RULES:
        if spec["rule_id"] in existing_ids:
            print(f"Skip (exists): {spec['rule_id']} {spec['rule_name']}")
            continue
        to_add.append(
            RuleConfig(
                rule_id=spec["rule_id"],
                rule_name=spec["rule_name"],
                rule_source="manual",
                created_by="demo-admin",
                expectation=spec["expectation"],
                category=spec["category"],
                column=spec.get("column"),
                kwargs=spec.get("kwargs") or {},
                severity=Severity.MEDIUM,
                weight=1.0,
                enabled=True,
                lifecycle_status="ACTIVE",
                metric_group="custom_sql",
            )
        )

    if not to_add:
        print(f"No new rules to add. Total rules: {len(cfg.rules)}")
        return 0

    updated = cfg.model_copy(update={"rules": [*cfg.rules, *to_add]})
    print(f"Adding {len(to_add)} rules -> total {len(updated.rules)}")

    if args.dry_run:
        for r in to_add:
            print(f"  + {r.rule_id} [{r.expectation}] {r.rule_name}")
        return 0

    save_table_config(updated)
    print(f"Saved {len(updated.rules)} rules to Delta for {TABLE_NAME}")
    print("\nNext steps:")
    print("  1. Refresh Rules tab in UI")
    print("  2. Run full table execution (Execution tab)")
    print("  3. python scripts/validate_performance_rollout.py --parallelism 5")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
