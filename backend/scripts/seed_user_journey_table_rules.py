#!/usr/bin/env python3
"""
Seed 48 DQ rules on workspace.synthetic_data.user_journey_table.

Covers all 42 registry expectation types (41 GE + QueryExpectations), with:
  - table partition (RECORD_CREATION_HOUR)
  - row_condition filters + parameterized meta ({{tenant}}, {{min_seconds}})
  - 7 cross-table QueryExpectations (joins across synthetic_data schema)

Usage:
  cd backend
  python scripts/seed_user_journey_table_rules.py --dry-run
  python scripts/seed_user_journey_table_rules.py
  python scripts/seed_user_journey_table_rules.py --replace
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONNECTION_ID = "c4fce040-f105-40dd-ab85-7eee34d4fe09"
TABLE_NAME = "workspace.synthetic_data.user_journey_table"
ROW_COUNT = 449_999
COLUMN_COUNT = 151

TENANT_PARAM_META: dict[str, Any] = {
    "default_parameters": {"tenant": "beam"},
    "parameter_schema": {"tenant": {"type": "string", "required": True}},
    "sql_engine_version": 1,
}

QE_PARAM_META: dict[str, Any] = {
    "default_parameters": {"tenant": "beam", "min_seconds": "100"},
    "parameter_schema": {
        "tenant": {"type": "string", "required": True},
        "min_seconds": {"type": "string", "required": False},
    },
    "sql_engine_version": 1,
}


def _qe(
    sql: str,
    *,
    operator: str = "equals",
    expected: str = "0",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "sql": sql.strip(),
        "assertion": {
            "operator": operator,
            "expectedValue": expected,
            "assertMode": "first_value",
        },
        "_meta": meta or {},
    }


def _tenant_kwargs(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    base = {
        "row_condition": "TENANT = '{{tenant}}'",
        "condition_parser": "great_expectations__experimental__",
    }
    if extra:
        base.update(extra)
    return base


JOURNEY_RULES: list[dict[str, Any]] = [
    # --- Completeness & Structure (8) ---
    {
        "rule_id": "R-J01",
        "rule_name": "SESSION ID Completeness",
        "expectation": "expect_column_values_to_not_be_null",
        "category": "Completeness & Structure",
        "column": "SESSION_ID",
        "kwargs": {},
    },
    {
        "rule_id": "R-J02",
        "rule_name": "USER ID Completeness (tenant filter)",
        "expectation": "expect_column_values_to_not_be_null",
        "category": "Completeness & Structure",
        "column": "USER_ID",
        "kwargs": _tenant_kwargs(),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J03",
        "rule_name": "SPORTS EVENT NAME Null When Low Playback",
        "expectation": "expect_column_values_to_be_null",
        "category": "Completeness & Structure",
        "column": "SPORTS_EVENT_NAME",
        "kwargs": {"row_condition": "HASPLAYBACK < 0.5", "mostly": 0.99},
    },
    {
        "rule_id": "R-J04",
        "rule_name": "USER ID Non-Null Proportion",
        "expectation": "expect_column_proportion_of_non_null_values_to_be_between",
        "category": "Completeness & Structure",
        "column": "USER_ID",
        "kwargs": {"min_value": 0.99, "max_value": 1.0},
    },
    {
        "rule_id": "R-J05",
        "rule_name": "PLATFORM Column Exists",
        "expectation": "expect_column_to_exist",
        "category": "Completeness & Structure",
        "column": "PLATFORM",
        "kwargs": {},
    },
    {
        "rule_id": "R-J06",
        "rule_name": "Table Column Count Range",
        "expectation": "expect_table_column_count_to_be_between",
        "category": "Completeness & Structure",
        "column": None,
        "kwargs": {"min_value": COLUMN_COUNT - 5, "max_value": COLUMN_COUNT + 5},
    },
    {
        "rule_id": "R-J07",
        "rule_name": "Table Column Count Exact",
        "expectation": "expect_table_column_count_to_equal",
        "category": "Completeness & Structure",
        "column": None,
        "kwargs": {"value": COLUMN_COUNT},
    },
    {
        "rule_id": "R-J08",
        "rule_name": "Core Columns Ordered Prefix",
        "expectation": "expect_table_columns_to_match_ordered_list",
        "category": "Completeness & Structure",
        "column": None,
        "kwargs": {
            "column_list": [
                "SM_RECORD_CREATION_HOUR",
                "RECORD_CREATION_HOUR",
                "SESSION_ID",
            ]
        },
    },
    {
        "rule_id": "R-J09",
        "rule_name": "Core Identity Columns Present",
        "expectation": "expect_table_columns_to_match_set",
        "category": "Completeness & Structure",
        "column": None,
        "kwargs": {
            "column_set": ["SESSION_ID", "USER_ID", "TENANT", "PLATFORM", "PROFILE_ID"]
        },
    },
    # --- Uniqueness & Distinctness (6) ---
    {
        "rule_id": "R-J10",
        "rule_name": "SESSION ID Uniqueness",
        "expectation": "expect_column_values_to_be_unique",
        "category": "Uniqueness & Distinctness",
        "column": "SESSION_ID",
        "kwargs": {},
    },
    {
        "rule_id": "R-J11",
        "rule_name": "USER ID vs USER ID STR Unique Within Row",
        "expectation": "expect_select_column_values_to_be_unique_within_record",
        "category": "Uniqueness & Distinctness",
        "columns": ["USER_ID", "USER_ID_STR"],
        "kwargs": {},
    },
    {
        "rule_id": "R-J12",
        "rule_name": "TENANT Distinct In Set",
        "expectation": "expect_column_distinct_values_to_be_in_set",
        "category": "Uniqueness & Distinctness",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id": "R-J13",
        "rule_name": "PLATFORM Distinct Contains Web",
        "expectation": "expect_column_distinct_values_to_contain_set",
        "category": "Uniqueness & Distinctness",
        "column": "PLATFORM",
        "kwargs": {"value_set": ["web"]},
    },
    {
        "rule_id": "R-J14",
        "rule_name": "PLATFORM Distinct Equals Set",
        "expectation": "expect_column_distinct_values_to_equal_set",
        "category": "Uniqueness & Distinctness",
        "column": "PLATFORM",
        "kwargs": {"value_set": ["tvset", "ios", "android", "web"]},
    },
    {
        "rule_id": "R-J15",
        "rule_name": "PLATFORM Unique Value Count",
        "expectation": "expect_column_unique_value_count_to_be_between",
        "category": "Uniqueness & Distinctness",
        "column": "PLATFORM",
        "kwargs": {"min_value": 4, "max_value": 4},
    },
    # --- Numeric & Distribution (11) ---
    {
        "rule_id": "R-J16",
        "rule_name": "Content Seconds Watched Range",
        "expectation": "expect_column_values_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 50_000, "mostly": 1.0},
    },
    {
        "rule_id": "R-J17",
        "rule_name": "Content Seconds Min Range",
        "expectation": "expect_column_min_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 100},
    },
    {
        "rule_id": "R-J18",
        "rule_name": "Content Seconds Max Range",
        "expectation": "expect_column_max_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 1000, "max_value": 50_000},
    },
    {
        "rule_id": "R-J19",
        "rule_name": "Content Seconds Mean Range",
        "expectation": "expect_column_mean_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 10_000},
    },
    {
        "rule_id": "R-J20",
        "rule_name": "Content Seconds Median Range",
        "expectation": "expect_column_median_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 10_000},
    },
    {
        "rule_id": "R-J21",
        "rule_name": "Content Seconds Stdev Range",
        "expectation": "expect_column_stdev_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 20_000},
    },
    {
        "rule_id": "R-J22",
        "rule_name": "Content Seconds Sum Range",
        "expectation": "expect_column_sum_to_be_between",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 1, "max_value": 5_000_000_000},
    },
    {
        "rule_id": "R-J23",
        "rule_name": "Initiated Total >= Qualified Seconds",
        "expectation": "expect_column_pair_values_A_to_be_greater_than_B",
        "category": "Numeric & Distribution",
        "column": None,
        "kwargs": {
            "column_A": "USER_INITIATED_TOTAL_SECONDS_WATCHED",
            "column_B": "USER_INITIATED_QUALIFIED_SECONDS_WATCHED",
            "mostly": 0.5,
        },
    },
    {
        "rule_id": "R-J24",
        "rule_name": "Content Seconds Z-Scores",
        "expectation": "expect_column_z_scores_to_be_less_than",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {"threshold": 5},
        "meta": {"execution_route": "sql"},
    },
    {
        "rule_id": "R-J25",
        "rule_name": "Content Seconds KL Divergence",
        "expectation": "expect_column_kl_divergence_to_be_less_than",
        "category": "Numeric & Distribution",
        "column": "TOTAL_CONTENT_SECONDS_WATCHED",
        "kwargs": {
            "threshold": 0.5,
            "partition_object": {
                "values": [0, 100, 500, 1000, 5000, 10000],
                "weights": [0.2, 0.2, 0.2, 0.2, 0.1, 0.1],
            },
        },
        "meta": {"execution_route": "sql"},
    },
    {
        "rule_id": "R-J26",
        "rule_name": "Stream Counts Row Sum (demo)",
        "expectation": "expect_multicolumn_sum_to_equal",
        "category": "Numeric & Distribution",
        "columns": ["UNIQUE_STREAM_WATCHED_COUNT", "UNIQUE_TITLE_WATCHED_COUNT"],
        "kwargs": {"sum_total": 0, "mostly": 0.01},
    },
    # --- Validity / Type / Pattern (14) ---
    {
        "rule_id": "R-J27",
        "rule_name": "PLATFORM In Allowed Set",
        "expectation": "expect_column_values_to_be_in_set",
        "category": "Validity / Type / Pattern",
        "column": "PLATFORM",
        "kwargs": {"value_set": ["tvset", "ios", "android", "web"]},
    },
    {
        "rule_id": "R-J28",
        "rule_name": "TENANT Type List",
        "expectation": "expect_column_values_to_be_in_type_list",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"type_list": ["STRING"]},
    },
    {
        "rule_id": "R-J29",
        "rule_name": "TENANT String Type",
        "expectation": "expect_column_values_to_be_of_type",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"type_": "STRING"},
    },
    {
        "rule_id": "R-J30",
        "rule_name": "TENANT Length Between",
        "expectation": "expect_column_value_lengths_to_be_between",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"min_value": 3, "max_value": 8},
    },
    {
        "rule_id": "R-J31",
        "rule_name": "TENANT Length Equals",
        "expectation": "expect_column_value_lengths_to_equal",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"value": 4},
    },
    {
        "rule_id": "R-J32",
        "rule_name": "TENANT Like Pattern",
        "expectation": "expect_column_values_to_match_like_pattern",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern": "%beam%"},
    },
    {
        "rule_id": "R-J33",
        "rule_name": "TENANT Like Pattern List",
        "expectation": "expect_column_values_to_match_like_pattern_list",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern_list": ["%beam%", "%b%"]},
    },
    {
        "rule_id": "R-J34",
        "rule_name": "SESSION ID Regex Match",
        "expectation": "expect_column_values_to_match_regex",
        "category": "Validity / Type / Pattern",
        "column": "SESSION_ID",
        "kwargs": {"regex": r".+"},
    },
    {
        "rule_id": "R-J35",
        "rule_name": "SESSION ID Regex List Match",
        "expectation": "expect_column_values_to_match_regex_list",
        "category": "Validity / Type / Pattern",
        "column": "SESSION_ID",
        "kwargs": {"regex_list": [r"^[0-9a-fA-F-]{8,}$", r".+"]},
    },
    {
        "rule_id": "R-J36",
        "rule_name": "TENANT Not Like Invalid",
        "expectation": "expect_column_values_to_not_match_like_pattern",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern": "%INVALID%"},
    },
    {
        "rule_id": "R-J37",
        "rule_name": "TENANT Not Like List",
        "expectation": "expect_column_values_to_not_match_like_pattern_list",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern_list": ["%INVALID%", "%NOPE%"]},
    },
    {
        "rule_id": "R-J38",
        "rule_name": "TENANT Not Regex Invalid",
        "expectation": "expect_column_values_to_not_match_regex",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"regex": r"^INVALID$"},
    },
    {
        "rule_id": "R-J39",
        "rule_name": "TENANT Not Regex List",
        "expectation": "expect_column_values_to_not_match_regex_list",
        "category": "Validity / Type / Pattern",
        "column": "TENANT",
        "kwargs": {"regex_list": [r"^INVALID$", r"^NOMATCH$"]},
    },
    # --- Table / Volume (2) ---
    {
        "rule_id": "R-J40",
        "rule_name": "Table Row Count Range",
        "expectation": "expect_table_row_count_to_be_between",
        "category": "Table / Volume",
        "column": None,
        "kwargs": {"min_value": 400_000, "max_value": 500_000},
    },
    {
        "rule_id": "R-J41",
        "rule_name": "Table Row Count Exact",
        "expectation": "expect_table_row_count_to_equal",
        "category": "Table / Volume",
        "column": None,
        "kwargs": {"value": ROW_COUNT},
    },
    # --- Custom SQL / QueryExpectations (7) ---
    {
        "rule_id": "R-J42",
        "rule_name": "QE — Journey Without Session Summary",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_journey_table j
            LEFT JOIN workspace.synthetic_data.user_session_summary u
              ON j.SESSION_ID = u.SESSION_ID AND j.TENANT = u.TENANT
            WHERE u.SESSION_ID IS NULL
              AND j.TENANT = '{{tenant}}'
            """
        ),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J43",
        "rule_name": "QE — Journey Without Search Session",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_journey_table j
            LEFT JOIN workspace.synthetic_data.search_session_summary s
              ON j.SESSION_ID = s.SESSION_ID AND j.TENANT = s.TENANT
            WHERE s.SESSION_ID IS NULL
              AND j.TENANT = '{{tenant}}'
            """
        ),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J44",
        "rule_name": "QE — High Content Seconds With Video Activity",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS matching_rows
            FROM workspace.synthetic_data.user_journey_table j
            INNER JOIN workspace.synthetic_data.user_video_stream_split_hb v
              ON j.USER_ID = v.USER_ID AND j.TENANT = v.TENANT
            WHERE j.TENANT = '{{tenant}}'
              AND j.TOTAL_CONTENT_SECONDS_WATCHED >= CAST('{{min_seconds}}' AS DOUBLE)
            """,
            operator="greater_than",
            expected="0",
        ),
        "meta": QE_PARAM_META,
    },
    {
        "rule_id": "R-J45",
        "rule_name": "QE — Duplicate SESSION ID In Journey",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM (
              SELECT SESSION_ID
              FROM workspace.synthetic_data.user_journey_table
              WHERE TENANT = '{{tenant}}'
              GROUP BY SESSION_ID
              HAVING COUNT(*) > 1
            ) d
            """
        ),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J46",
        "rule_name": "QE — Journey vs Session Distinct Count Parity",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT ABS(
              (SELECT COUNT(DISTINCT SESSION_ID) FROM workspace.synthetic_data.user_journey_table WHERE TENANT = '{{tenant}}')
              -
              (SELECT COUNT(DISTINCT SESSION_ID) FROM workspace.synthetic_data.user_session_summary WHERE TENANT = '{{tenant}}')
            ) AS count_diff
            """,
            operator="less_than_or_equal",
            expected="1000",
        ),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J47",
        "rule_name": "QE — Playback Flag Without Content Seconds",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_journey_table
            WHERE TENANT = '{{tenant}}'
              AND HASPLAYBACK > 0.5
              AND COALESCE(TOTAL_CONTENT_SECONDS_WATCHED, 0) <= 0
            """
        ),
        "meta": TENANT_PARAM_META,
    },
    {
        "rule_id": "R-J48",
        "rule_name": "QE — Profile Journey Join Integrity",
        "expectation": "QueryExpectations",
        "category": "Custom SQL / Query-Based",
        "column": None,
        "kwargs": _qe(
            """
            SELECT COUNT(*) AS violation_count
            FROM workspace.synthetic_data.user_journey_table j
            LEFT JOIN workspace.synthetic_data.user_session_summary u
              ON j.SESSION_ID = u.SESSION_ID
             AND j.USER_ID = u.USER_ID
             AND j.TENANT = u.TENANT
            WHERE j.TENANT = '{{tenant}}'
              AND u.USER_ID IS NULL
            """
        ),
        "meta": TENANT_PARAM_META,
    },
]


def _to_rule_config(spec: dict[str, Any]):
    from app.domain.models import RuleConfig, Severity

    kwargs = dict(spec.get("kwargs") or {})
    meta = dict(spec.get("meta") or {})
    qe_meta = kwargs.pop("_meta", None)
    if qe_meta:
        meta.update(qe_meta)

    return RuleConfig(
        rule_id=spec["rule_id"],
        rule_name=spec["rule_name"],
        rule_source="manual",
        created_by="demo-admin",
        expectation=spec["expectation"],
        category=spec["category"],
        column=spec.get("column"),
        columns=spec.get("columns"),
        kwargs=kwargs,
        severity=Severity.HIGH if spec["expectation"] == "expect_column_values_to_not_be_null" else Severity.MEDIUM,
        weight=10.0 if spec["rule_id"] in {"R-J01", "R-J10", "R-J42"} else 1.0,
        enabled=True,
        meta=meta,
        lifecycle_status="ACTIVE",
        metric_group="custom_sql",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace all rules on the table (drops existing rules like R-66).",
    )
    args = parser.parse_args()

    from app.domain.models import DatasourceType, PartitionConfig, TableConfig
    from app.services.config_store import load_table_config, save_table_config

    cfg = load_table_config(DatasourceType.databricks, TABLE_NAME, connection_id=CONNECTION_ID)
    if cfg is None:
        print(f"No config for {TABLE_NAME} — create table config in UI first.")
        return 1

    new_rules = [_to_rule_config(spec) for spec in JOURNEY_RULES]
    partition = PartitionConfig(column="RECORD_CREATION_HOUR", lookback_days=7)

    if args.replace:
        merged_rules = new_rules
        action = "replace"
    else:
        existing_ids = {r.rule_id for r in cfg.rules}
        merged_rules = list(cfg.rules)
        for rule in new_rules:
            if rule.rule_id in existing_ids:
                print(f"Skip (exists): {rule.rule_id} {rule.rule_name}")
                continue
            merged_rules.append(rule)
        action = "merge"

    updated = cfg.model_copy(update={"rules": merged_rules, "partition": partition})
    expectations = {r.expectation for r in new_rules}
    print(f"{action}: {len(new_rules)} specs -> {len(updated.rules)} total rules on {TABLE_NAME}")
    print(f"Unique expectation types in seed set: {len(expectations)}")
    print(f"Partition: {partition.column} lookback={partition.lookback_days}d")

    if args.dry_run:
        for r in new_rules:
            extra = ""
            if r.kwargs.get("row_condition"):
                extra = " [filtered]"
            if r.meta.get("default_parameters"):
                extra += " [parameterized]"
            print(f"  {r.rule_id} [{r.expectation}] {r.rule_name}{extra}")
        return 0

    save_table_config(updated)
    print(f"Saved to Delta. Refresh Rules tab for {TABLE_NAME}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
