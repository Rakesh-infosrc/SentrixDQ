# Phase 2d SQL vs Spark Parity Report

**Table:** `workspace.synthetic_data.user_video_stream_split_hb`  
**Expectations tested:** 8  

| Expectation | SQL status | Spark status | Match | SQL ms | Spark total ms | Spark rule ms |
|---|---|---|---|---:|---:|---:|
| `expect_column_values_to_be_of_type` | PASS | PASS | yes | 2084.06 | 9015.16 | 5030.32 |
| `expect_column_values_to_be_in_type_list` | PASS | PASS | yes | 1752.35 | 542.25 | 65.98 |
| `expect_column_value_lengths_to_be_between` | PASS | PASS | yes | 15549.99 | 4025.99 | 3542.34 |
| `expect_column_value_lengths_to_equal` | PASS | PASS | yes | 16696.7 | 4355.66 | 3890.65 |
| `expect_column_values_to_match_regex` | PASS | PASS | yes | 15631.35 | 2985.11 | 2506.99 |
| `expect_column_values_to_not_match_regex` | PASS | PASS | yes | 18827.06 | 5523.68 | 4956.29 |
| `expect_column_values_to_match_regex_list` | PASS | PASS | yes | 29490.33 | 3242.27 | 2731.03 |
| `expect_column_values_to_not_match_regex_list` | PASS | PASS | yes | 17190.69 | 3249.3 | 2754.46 |

**Overall parity:** PASS — all 8/8 statuses match

## Notes

- Datatype rules require **PySpark type class names** (`StringType`, not `STRING`). The Spark executor normalizes warehouse shorthand via `normalize_spark_type_kwargs()` before calling GE.
- Length and regex expectations show the largest Spark wins on row-scan workloads (2.5–5× faster per rule with warm session).
- Statistical expectations (`expect_column_kl_divergence_to_be_less_than`, `expect_column_z_scores_to_be_less_than`, `expect_column_median_to_be_between`, `expect_column_stdev_to_be_between`) remain **SQL-only** by design.

## Migration parity verdict

**PASS** — Phase 2d expectations are safe to route through Spark with SQL fallback enabled.

```json
[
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
]
```
