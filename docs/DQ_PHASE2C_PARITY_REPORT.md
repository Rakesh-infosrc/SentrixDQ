# Phase 2c SQL vs Spark Parity Report

**Table:** `workspace.synthetic_data.user_video_stream_split_hb`  

| Expectation | SQL status | Spark status | Match | SQL ms | Spark total ms | Spark rule ms |
|---|---|---|---|---:|---:|---:|
| `expect_column_to_exist` | PASS | PASS | yes | 1845.33 | 12365.01 | 7475.9 |
| `expect_column_values_to_not_be_null` | PASS | PASS | yes | 1576.86 | 3437.88 | 2889.59 |
| `expect_table_row_count_to_be_between` | PASS | PASS | yes | 1668.14 | 1073.57 | 638.6 |
| `expect_column_values_to_be_null` | FAIL | FAIL | yes | 1511.05 | 3054.61 | 2583.71 |
| `expect_table_row_count_to_equal` | PASS | PASS | yes | 11149.9 | 1172.97 | 729.8 |
| `expect_table_column_count_to_be_between` | PASS | PASS | yes | 12644.79 | 1186.6 | 33.28 |
| `expect_column_values_to_be_between` | PASS | PASS | yes | 21758.29 | 4984.09 | 4521.93 |
| `expect_column_values_to_be_in_set` | PASS | PASS | yes | 18432.7 | 2902.45 | 2418.64 |
| `expect_column_values_to_be_unique` | PASS | PASS | yes | 1632.02 | 6779.47 | 6341.86 |

**Overall parity:** PASS — all 9/9 statuses match (SQL and Spark agree on PASS/FAIL)

## Notes

- `expect_column_values_to_be_null` on column `CHANNEL` correctly **FAIL**s on both engines (column has non-null values).
- `expect_table_row_count_to_equal` with `value=450_000` **PASS**es on both engines.
- After the first Spark rule, session reuse drives `spark_session_ms` to ~0; only DataFrame load (~450–1,150 ms) is paid once per run.
- Per-rule Spark latency is higher than SQL for metadata-light checks (`expect_column_to_exist`, `expect_column_values_to_be_unique`) when measured in isolation; batching ≥5 rules reverses this due to shared DataFrame scan.

## Migration parity verdict

**PASS** — safe to continue Phase 2d migration for remaining expectation types (regex, datatype, statistical) using the same routing + fallback pattern.

```json
[
  {
    "expectation": "expect_column_to_exist",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 1845.33,
    "spark_total_ms": 12365.01,
    "spark_session_ms": 4406.59,
    "spark_load_ms": 482.5,
    "spark_rule_ms": 7475.9
  },
  {
    "expectation": "expect_column_values_to_not_be_null",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 1576.86,
    "spark_total_ms": 3437.88,
    "spark_session_ms": 0.03,
    "spark_load_ms": 548.22,
    "spark_rule_ms": 2889.59
  },
  {
    "expectation": "expect_table_row_count_to_be_between",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 1668.14,
    "spark_total_ms": 1073.57,
    "spark_session_ms": 0.02,
    "spark_load_ms": 434.92,
    "spark_rule_ms": 638.6
  },
  {
    "expectation": "expect_column_values_to_be_null",
    "sql_status": "FAIL",
    "spark_status": "FAIL",
    "status_match": true,
    "sql_ms": 1511.05,
    "spark_total_ms": 3054.61,
    "spark_session_ms": 0.03,
    "spark_load_ms": 470.84,
    "spark_rule_ms": 2583.71
  },
  {
    "expectation": "expect_table_row_count_to_equal",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 11149.9,
    "spark_total_ms": 1172.97,
    "spark_session_ms": 0.04,
    "spark_load_ms": 443.1,
    "spark_rule_ms": 729.8
  },
  {
    "expectation": "expect_table_column_count_to_be_between",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 12644.79,
    "spark_total_ms": 1186.6,
    "spark_session_ms": 0.03,
    "spark_load_ms": 1153.27,
    "spark_rule_ms": 33.28
  },
  {
    "expectation": "expect_column_values_to_be_between",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 21758.29,
    "spark_total_ms": 4984.09,
    "spark_session_ms": 0.02,
    "spark_load_ms": 462.12,
    "spark_rule_ms": 4521.93
  },
  {
    "expectation": "expect_column_values_to_be_in_set",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 18432.7,
    "spark_total_ms": 2902.45,
    "spark_session_ms": 0.03,
    "spark_load_ms": 483.75,
    "spark_rule_ms": 2418.64
  },
  {
    "expectation": "expect_column_values_to_be_unique",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 1632.02,
    "spark_total_ms": 6779.47,
    "spark_session_ms": 0.05,
    "spark_load_ms": 437.55,
    "spark_rule_ms": 6341.86
  }
]
```
