# Phase 2b Spark vs SQL Benchmark

**Table:** `workspace.synthetic_data.user_video_stream_split_hb`  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  

| Expectation | SQL ms | Spark session ms | Spark load ms | Spark rule ms | Spark total ms | Status match |
|---|---:|---:|---:|---:|---:|---|
| `expect_column_to_exist` | 16556.35 | 24426.12 | 5987.99 | 12897.53 | 30414.15 | yes |
| `expect_column_values_to_not_be_null` | 12993.3 | 0.02 | 813.76 | 14126.74 | 813.81 | yes |
| `expect_table_row_count_to_be_between` | 2264.41 | 0.04 | 561.34 | 876.23 | 561.4 | yes |

## Raw JSON

```json
{
  "table": "workspace.synthetic_data.user_video_stream_split_hb",
  "connection_id": "c4fce040-f105-40dd-ab85-7eee34d4fe09",
  "rules": [
    {
      "expectation": "expect_column_to_exist",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 16556.35,
      "spark_session_ms": 24426.12,
      "spark_dataframe_load_ms": 5987.99,
      "spark_rule_ms": 12897.53,
      "spark_total_ms": 30414.15
    },
    {
      "expectation": "expect_column_values_to_not_be_null",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 12993.3,
      "spark_session_ms": 0.02,
      "spark_dataframe_load_ms": 813.76,
      "spark_rule_ms": 14126.74,
      "spark_total_ms": 813.81
    },
    {
      "expectation": "expect_table_row_count_to_be_between",
      "sql_status": "PASS",
      "spark_status": "PASS",
      "status_match": true,
      "sql_ms": 2264.41,
      "spark_session_ms": 0.04,
      "spark_dataframe_load_ms": 561.34,
      "spark_rule_ms": 876.23,
      "spark_total_ms": 561.4
    }
  ]
}
```
