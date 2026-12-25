"""Spark-migrated GE expectations and benchmark rule templates (Phase 2b–2e)."""

from __future__ import annotations

from typing import Any

# Phase 2b
_PHASE_2B: frozenset[str] = frozenset(
    {
        "expect_column_to_exist",
        "expect_column_values_to_not_be_null",
        "expect_table_row_count_to_be_between",
    }
)

# Phase 2c
_PHASE_2C: frozenset[str] = frozenset(
    {
        "expect_column_values_to_be_null",
        "expect_table_row_count_to_equal",
        "expect_table_column_count_to_be_between",
        "expect_column_values_to_be_between",
        "expect_column_values_to_be_in_set",
        "expect_column_values_to_be_unique",
    }
)

# Phase 2d — datatype, length, regex
_PHASE_2D: frozenset[str] = frozenset(
    {
        "expect_column_values_to_be_of_type",
        "expect_column_values_to_be_in_type_list",
        "expect_column_value_lengths_to_be_between",
        "expect_column_value_lengths_to_equal",
        "expect_column_values_to_match_regex",
        "expect_column_values_to_not_match_regex",
        "expect_column_values_to_match_regex_list",
        "expect_column_values_to_not_match_regex_list",
    }
)

# Phase 3a — table schema metadata (column list / count; no row scan)
_PHASE_3A: frozenset[str] = frozenset(
    {
        "expect_table_column_count_to_equal",
        "expect_table_columns_to_match_ordered_list",
        "expect_table_columns_to_match_set",
    }
)

# Phase 3b — column aggregates (mean, median, stdev, sum, non-null proportion)
_PHASE_3B: frozenset[str] = frozenset(
    {
        "expect_column_proportion_of_non_null_values_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
    }
)

# Phase 3c — multicolumn row rules (within-record uniqueness, pair compare, row sum)
_PHASE_3C: frozenset[str] = frozenset(
    {
        "expect_select_column_values_to_be_unique_within_record",
        "expect_column_pair_values_A_to_be_greater_than_B",
        "expect_multicolumn_sum_to_equal",
    }
)

# Phase 2e — LIKE, distinct-value, simple aggregates (min/max only)
_PHASE_2E: frozenset[str] = frozenset(
    {
        "expect_column_values_to_match_like_pattern",
        "expect_column_values_to_match_like_pattern_list",
        "expect_column_values_to_not_match_like_pattern",
        "expect_column_values_to_not_match_like_pattern_list",
        "expect_column_distinct_values_to_be_in_set",
        "expect_column_distinct_values_to_contain_set",
        "expect_column_distinct_values_to_equal_set",
        "expect_column_unique_value_count_to_be_between",
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
    }
)

# All expectations approved for Spark execution (requires allowlist + DQ_SPARK_EXECUTION_ENABLED).
SPARK_MIGRATED_EXPECTATIONS: frozenset[str] = (
    _PHASE_2B | _PHASE_2C | _PHASE_2D | _PHASE_2E | _PHASE_3A | _PHASE_3B | _PHASE_3C
)

# Backward-compatible alias
SPARK_PHASE_2B_EXPECTATIONS = SPARK_MIGRATED_EXPECTATIONS

# Permanently SQL-routed expectations (never Spark).
PERMANENT_SQL_EXPECTATIONS: frozenset[str] = frozenset({"QueryExpectations"})

# Deferred from Spark migration (advanced statistical / distribution).
DEFERRED_SPARK_EXPECTATIONS: frozenset[str] = frozenset(
    {
        "expect_column_z_scores_to_be_less_than",
        "expect_column_kl_divergence_to_be_less_than",
    }
)

# Remaining GE expectations in the product registry not yet on Spark.
REMAINING_SQL_ONLY_GE_EXPECTATIONS: frozenset[str] = frozenset()

# Column-map expectations that aggregate when ``columns`` has multiple entries.
SPARK_MULTI_COLUMN_EXPECTATIONS: frozenset[str] = frozenset(
    {
        "expect_column_values_to_not_be_null",
        "expect_column_values_to_be_null",
        "expect_column_values_to_be_unique",
        "expect_column_values_to_match_regex",
    }
)

_PHASE_2BC_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "EXIST",
        "expectation": "expect_column_to_exist",
        "column": "TENANT",
        "kwargs": {},
    },
    {
        "rule_id_prefix": "NOTNULL",
        "expectation": "expect_column_values_to_not_be_null",
        "columns": ["TENANT"],
        "kwargs": {},
    },
    {
        "rule_id_prefix": "ROWCOUNT-BETWEEN",
        "expectation": "expect_table_row_count_to_be_between",
        "kwargs": {"min_value": 1, "max_value": 1_000_000},
    },
    {
        "rule_id_prefix": "ISNULL",
        "expectation": "expect_column_values_to_be_null",
        "columns": ["CHANNEL"],
        "kwargs": {},
    },
    {
        "rule_id_prefix": "ROWCOUNT-EQ",
        "expectation": "expect_table_row_count_to_equal",
        "kwargs": {"value": 450_000},
    },
    {
        "rule_id_prefix": "COLCOUNT",
        "expectation": "expect_table_column_count_to_be_between",
        "kwargs": {"min_value": 70, "max_value": 90},
    },
    {
        "rule_id_prefix": "BETWEEN",
        "expectation": "expect_column_values_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 86_400},
    },
    {
        "rule_id_prefix": "INSET",
        "expectation": "expect_column_values_to_be_in_set",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id_prefix": "UNIQUE",
        "expectation": "expect_column_values_to_be_unique",
        "columns": ["PLAYBACK_ID"],
        "kwargs": {},
    },
]

PHASE2D_RULE_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "OF-TYPE",
        "expectation": "expect_column_values_to_be_of_type",
        "column": "TENANT",
        "kwargs": {"type_": "STRING"},
    },
    {
        "rule_id_prefix": "IN-TYPE-LIST",
        "expectation": "expect_column_values_to_be_in_type_list",
        "column": "TENANT",
        "kwargs": {"type_list": ["STRING"]},
    },
    {
        "rule_id_prefix": "LEN-BETWEEN",
        "expectation": "expect_column_value_lengths_to_be_between",
        "column": "TENANT",
        "kwargs": {"min_value": 1, "max_value": 20},
    },
    {
        "rule_id_prefix": "LEN-EQUAL",
        "expectation": "expect_column_value_lengths_to_equal",
        "column": "TENANT",
        "kwargs": {"value": 4},
    },
    {
        "rule_id_prefix": "REGEX-MATCH",
        "expectation": "expect_column_values_to_match_regex",
        "columns": ["TENANT"],
        "kwargs": {"regex": r"^[a-z]+$"},
    },
    {
        "rule_id_prefix": "REGEX-NOT-MATCH",
        "expectation": "expect_column_values_to_not_match_regex",
        "column": "TENANT",
        "kwargs": {"regex": r"^INVALID$"},
    },
    {
        "rule_id_prefix": "REGEX-MATCH-LIST",
        "expectation": "expect_column_values_to_match_regex_list",
        "column": "TENANT",
        "kwargs": {"regex_list": [r"^[a-z]+$", r"^beam$"]},
    },
    {
        "rule_id_prefix": "REGEX-NOT-MATCH-LIST",
        "expectation": "expect_column_values_to_not_match_regex_list",
        "column": "TENANT",
        "kwargs": {"regex_list": [r"^INVALID$", r"^NOMATCH$"]},
    },
]

PHASE3A_RULE_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "COLCOUNT-EQ",
        "expectation": "expect_table_column_count_to_equal",
        "kwargs": {"value": 80},
    },
    {
        "rule_id_prefix": "COLS-ORDERED",
        "expectation": "expect_table_columns_to_match_ordered_list",
        "kwargs": {"column_list": ["TENANT", "PLAYBACK_ID", "CONTENT_SECONDS_WATCHED"]},
    },
    {
        "rule_id_prefix": "COLS-SET",
        "expectation": "expect_table_columns_to_match_set",
        "kwargs": {"column_set": ["TENANT", "PLAYBACK_ID"]},
    },
]

PHASE3B_RULE_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "NONNULL-PCT",
        "expectation": "expect_column_proportion_of_non_null_values_to_be_between",
        "column": "TENANT",
        "kwargs": {"min_value": 0.9, "max_value": 1.0},
    },
    {
        "rule_id_prefix": "MEAN-BETWEEN",
        "expectation": "expect_column_mean_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 86_400},
    },
    {
        "rule_id_prefix": "MEDIAN-BETWEEN",
        "expectation": "expect_column_median_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 86_400},
    },
    {
        "rule_id_prefix": "STDEV-BETWEEN",
        "expectation": "expect_column_stdev_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 50_000},
    },
    {
        "rule_id_prefix": "SUM-BETWEEN",
        "expectation": "expect_column_sum_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 10_000_000_000},
    },
]

PHASE3C_RULE_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "WITHIN-RECORD",
        "expectation": "expect_select_column_values_to_be_unique_within_record",
        "columns": ["USER_ID", "USER_ID_STR"],
        "kwargs": {},
    },
    {
        "rule_id_prefix": "PAIR-GT",
        "expectation": "expect_column_pair_values_A_to_be_greater_than_B",
        "kwargs": {
            "column_A": "CONTENT_SECONDS_WATCHED",
            "column_B": "AD_SECONDS_WATCHED",
        },
    },
    {
        "rule_id_prefix": "MULTI-SUM",
        "expectation": "expect_multicolumn_sum_to_equal",
        "columns": ["CONTENT_SECONDS_WATCHED", "AD_SECONDS_WATCHED"],
        "kwargs": {"sum_total": 86_400},
    },
]

PHASE2E_RULE_SPECS: list[dict[str, Any]] = [
    {
        "rule_id_prefix": "LIKE-MATCH",
        "expectation": "expect_column_values_to_match_like_pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern": "%beam%"},
    },
    {
        "rule_id_prefix": "LIKE-MATCH-LIST",
        "expectation": "expect_column_values_to_match_like_pattern_list",
        "column": "TENANT",
        "kwargs": {"like_pattern_list": ["%beam%", "%b%"]},
    },
    {
        "rule_id_prefix": "LIKE-NOT-MATCH",
        "expectation": "expect_column_values_to_not_match_like_pattern",
        "column": "TENANT",
        "kwargs": {"like_pattern": "%INVALID%"},
    },
    {
        "rule_id_prefix": "LIKE-NOT-MATCH-LIST",
        "expectation": "expect_column_values_to_not_match_like_pattern_list",
        "column": "TENANT",
        "kwargs": {"like_pattern_list": ["%INVALID%", "%NOPE%"]},
    },
    {
        "rule_id_prefix": "DISTINCT-IN-SET",
        "expectation": "expect_column_distinct_values_to_be_in_set",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id_prefix": "DISTINCT-CONTAIN",
        "expectation": "expect_column_distinct_values_to_contain_set",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id_prefix": "DISTINCT-EQUAL",
        "expectation": "expect_column_distinct_values_to_equal_set",
        "column": "TENANT",
        "kwargs": {"value_set": ["beam"]},
    },
    {
        "rule_id_prefix": "UNIQUE-COUNT",
        "expectation": "expect_column_unique_value_count_to_be_between",
        "column": "TENANT",
        "kwargs": {"min_value": 1, "max_value": 5},
    },
    {
        "rule_id_prefix": "MIN-BETWEEN",
        "expectation": "expect_column_min_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 86_400},
    },
    {
        "rule_id_prefix": "MAX-BETWEEN",
        "expectation": "expect_column_max_to_be_between",
        "column": "CONTENT_SECONDS_WATCHED",
        "kwargs": {"min_value": 0, "max_value": 86_400},
    },
]

LIKE_BENCHMARK_SPECS: list[dict[str, Any]] = [
    s for s in PHASE2E_RULE_SPECS if "like_pattern" in s["expectation"]
]

DISTINCT_BENCHMARK_SPECS: list[dict[str, Any]] = [
    s
    for s in PHASE2E_RULE_SPECS
    if s["expectation"].startswith("expect_column_distinct")
    or s["expectation"] == "expect_column_unique_value_count_to_be_between"
]

AGGREGATE_BENCHMARK_SPECS: list[dict[str, Any]] = [
    s
    for s in PHASE2E_RULE_SPECS + PHASE3B_RULE_SPECS
    if s["expectation"]
    in {
        "expect_column_min_to_be_between",
        "expect_column_max_to_be_between",
        "expect_column_mean_to_be_between",
        "expect_column_median_to_be_between",
        "expect_column_stdev_to_be_between",
        "expect_column_sum_to_be_between",
    }
]

DATATYPE_BENCHMARK_SPECS: list[dict[str, Any]] = [
    s
    for s in PHASE2D_RULE_SPECS
    if s["expectation"]
    in {
        "expect_column_values_to_be_of_type",
        "expect_column_values_to_be_in_type_list",
        "expect_column_value_lengths_to_be_between",
        "expect_column_value_lengths_to_equal",
    }
]

REGEX_BENCHMARK_SPECS: list[dict[str, Any]] = [
    s for s in PHASE2D_RULE_SPECS if "regex" in s["expectation"]
]

MIGRATED_RULE_SPECS: list[dict[str, Any]] = (
    _PHASE_2BC_SPECS
    + PHASE2D_RULE_SPECS
    + PHASE2E_RULE_SPECS
    + PHASE3A_RULE_SPECS
    + PHASE3B_RULE_SPECS
    + PHASE3C_RULE_SPECS
)


def spark_allowlist_csv() -> str:
    return ",".join(sorted(SPARK_MIGRATED_EXPECTATIONS))


def _with_rule_ids(specs: list[dict[str, Any]], *, prefix: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, tpl in enumerate(specs):
        spec = dict(tpl)
        spec["rule_id"] = f"{prefix}-{spec['rule_id_prefix']}-{i + 1:03d}"
        out.append(spec)
    return out


def build_benchmark_rules(count: int) -> list[dict[str, Any]]:
    """Build ``count`` benchmark rule specs by cycling all migrated templates."""
    if count < 1:
        raise ValueError("count must be >= 1")
    specs: list[dict[str, Any]] = []
    templates = MIGRATED_RULE_SPECS
    for i in range(count):
        tpl = templates[i % len(templates)]
        spec = dict(tpl)
        spec["rule_id"] = f"BENCH-{spec['rule_id_prefix']}-{i + 1:03d}"
        specs.append(spec)
    return specs


def build_datatype_benchmark_rules() -> list[dict[str, Any]]:
    return _with_rule_ids(DATATYPE_BENCHMARK_SPECS, prefix="DTYPE")


def build_regex_benchmark_rules() -> list[dict[str, Any]]:
    return _with_rule_ids(REGEX_BENCHMARK_SPECS, prefix="REGEX")


def build_like_benchmark_rules() -> list[dict[str, Any]]:
    return _with_rule_ids(LIKE_BENCHMARK_SPECS, prefix="LIKE")


def build_distinct_benchmark_rules() -> list[dict[str, Any]]:
    return _with_rule_ids(DISTINCT_BENCHMARK_SPECS, prefix="DISTINCT")


def build_aggregate_benchmark_rules() -> list[dict[str, Any]]:
    return _with_rule_ids(AGGREGATE_BENCHMARK_SPECS, prefix="AGG")
