# Phase 2d Spark vs SQL Benchmark

**Table:** `workspace.synthetic_data.user_video_stream_split_hb` (450k rows)  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  
**Migrated expectations:** 17 (Phase 2b + 2c + 2d)  
**Run date:** 2026-06-24  

## Datatype / length / regex batch comparison

Each batch runs all rules in one Spark session (shared DataFrame load).

| Batch | Rules | SQL total ms | Spark total ms | Spark rules ms | Speedup | Parity |
|---|---:|---:|---:|---:|---:|---|
| datatype+length | 4 | 43,339 | 6,913 | 6,398 | **6.3×** | 4/4 |
| regex | 4 | 65,302 | 29,435 | 9,634 | **2.2×** | 4/4 |

Regex batch Spark total includes one-time session/load overhead; per-rule Spark execution is **2.5–7.5×** faster than SQL for row-scan regex checks.

## Recommendation

Phase 2d datatype/length/regex expectations are **parity-safe** and benefit from Spark batching. Proceed to **Phase 2e (final migration)**:

1. LIKE pattern expectations (`match_like_pattern`, `not_match_like_pattern`, list variants)
2. Remaining non-statistical column rules (`distinct_values_*`, `unique_value_count_to_be_between`, pair comparisons)
3. Keep **QueryExpectations / custom SQL** on SQL Warehouse permanently
4. Keep **statistical / distribution** rules on SQL (`kl_divergence`, `z_scores`, `median`, `stdev`, `mean`, etc.)
5. Enable Spark via allowlist for tables with **≥5 rules** (Phase 2c break-even); SQL fallback stays on

## Datatype / length / regex batch comparison (detail)

| Batch | Rules | SQL total ms | Spark total ms | Spark rules ms | Delta ms | Faster | Parity |
|---|---:|---:|---:|---:|---:|---|---:|
| datatype+length | 4 | 43338.59 | 6913.3 | 6397.6 | -36425.29 | spark | 4/4 |
| regex | 4 | 65302.36 | 29435.4 | 9634.39 | -35866.96 | spark | 4/4 |


## Recommendation

Phase 2d datatype/length/regex expectations are parity-safe and benefit from Spark batching. Proceed to final migration phase (LIKE patterns, remaining table-level rules, custom SQL stays on SQL).

## Raw JSON

```json
{
  "table": "workspace.synthetic_data.user_video_stream_split_hb",
  "connection_id": "c4fce040-f105-40dd-ab85-7eee34d4fe09",
  "migrated_expectations": [
    "expect_column_to_exist",
    "expect_column_value_lengths_to_be_between",
    "expect_column_value_lengths_to_equal",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_be_in_type_list",
    "expect_column_values_to_be_null",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_match_regex",
    "expect_column_values_to_match_regex_list",
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_not_match_regex",
    "expect_column_values_to_not_match_regex_list",
    "expect_table_column_count_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_table_row_count_to_equal"
  ],
  "parity": [
    {
      "expectation": "expect_column_values_to_be_of_type",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 2084.06,
      "spark_total_ms": 9015.16,
      "spark_session_ms": 3432.62,
      "spark_load_ms": 552.15,
      "spark_rule_ms": 5030.32
    },
    {
      "expectation": "expect_column_values_to_be_in_type_list",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 1752.35,
      "spark_total_ms": 542.25,
      "spark_session_ms": 0.05,
      "spark_load_ms": 476.17,
      "spark_rule_ms": 65.98
    },
    {
      "expectation": "expect_column_value_lengths_to_be_between",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 15549.99,
      "spark_total_ms": 4025.99,
      "spark_session_ms": 0.03,
      "spark_load_ms": 483.58,
      "spark_rule_ms": 3542.34
    },
    {
      "expectation": "expect_column_value_lengths_to_equal",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 16696.7,
      "spark_total_ms": 4355.66,
      "spark_session_ms": 0.02,
      "spark_load_ms": 464.96,
      "spark_rule_ms": 3890.65
    },
    {
      "expectation": "expect_column_values_to_match_regex",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 15631.35,
      "spark_total_ms": 2985.11,
      "spark_session_ms": 0.04,
      "spark_load_ms": 478.05,
      "spark_rule_ms": 2506.99
    },
    {
      "expectation": "expect_column_values_to_not_match_regex",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 18827.06,
      "spark_total_ms": 5523.68,
      "spark_session_ms": 0.02,
      "spark_load_ms": 567.36,
      "spark_rule_ms": 4956.29
    },
    {
      "expectation": "expect_column_values_to_match_regex_list",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 29490.33,
      "spark_total_ms": 3242.27,
      "spark_session_ms": 0.02,
      "spark_load_ms": 511.2,
      "spark_rule_ms": 2731.03
    },
    {
      "expectation": "expect_column_values_to_not_match_regex_list",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 17190.69,
      "spark_total_ms": 3249.3,
      "spark_session_ms": 0.02,
      "spark_load_ms": 494.81,
      "spark_rule_ms": 2754.46
    }
  ],
  "groups": [],
  "category_batches": [
    {
      "label": "datatype+length",
      "rule_count": 4,
      "sql_total_ms": 43338.59,
      "spark_total_ms": 6913.3,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 515.65,
      "spark_rules_ms": 6397.6,
      "delta_ms": -36425.29,
      "faster_engine": "spark",
      "status_match_count": 4,
      "per_rule": [
        {
          "expectation": "expect_column_values_to_be_of_type",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 1734.47,
          "spark_ms": 46.94
        },
        {
          "expectation": "expect_column_values_to_be_in_type_list",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 957.25,
          "spark_ms": 23.57
        },
        {
          "expectation": "expect_column_value_lengths_to_be_between",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 21056.84,
          "spark_ms": 3334.15
        },
        {
          "expectation": "expect_column_value_lengths_to_equal",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 19589.9,
          "spark_ms": 2992.92
        }
      ]
    },
    {
      "label": "regex",
      "rule_count": 4,
      "sql_total_ms": 65302.36,
      "spark_total_ms": 29435.4,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 19800.97,
      "spark_rules_ms": 9634.39,
      "delta_ms": -35866.96,
      "faster_engine": "spark",
      "status_match_count": 4,
      "per_rule": [
        {
          "expectation": "expect_column_values_to_match_regex",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 17990.61,
          "spark_ms": 2407.36
        },
        {
          "expectation": "expect_column_values_to_not_match_regex",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 12995.67,
          "spark_ms": 2336.67
        },
        {
          "expectation": "expect_column_values_to_match_regex_list",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 14033.46,
          "spark_ms": 2683.83
        },
        {
          "expectation": "expect_column_values_to_not_match_regex_list",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 20282.53,
          "spark_ms": 2206.48
        }
      ]
    }
  ],
  "recommendation": "Phase 2d datatype/length/regex expectations are parity-safe and benefit from Spark batching. Proceed to final migration phase (LIKE patterns, remaining table-level rules, custom SQL stays on SQL)."
}
```
