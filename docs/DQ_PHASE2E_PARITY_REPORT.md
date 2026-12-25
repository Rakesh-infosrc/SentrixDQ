# Phase 2e SQL vs Spark Parity Report

**Table:** `workspace.synthetic_data.user_video_stream_split_hb`  
**Expectations tested:** 10  

| Expectation | SQL status | Spark status | Match | SQL ms | Spark total ms | Spark rule ms |
|---|---|---|---|---:|---:|---:|
| `expect_column_values_to_match_like_pattern` | PASS | ERROR | NO | 59910.63 | 31755.22 | 162.0 |
| `expect_column_values_to_match_like_pattern_list` | PASS | ERROR | NO | 27850.29 | 709.17 | 30.01 |
| `expect_column_values_to_not_match_like_pattern` | PASS | ERROR | NO | 23024.66 | 868.04 | 165.24 |
| `expect_column_values_to_not_match_like_pattern_list` | PASS | ERROR | NO | 14897.05 | 1531.37 | 44.88 |
| `expect_column_distinct_values_to_be_in_set` | PASS | ERROR | NO | 16408.02 | 2344.75 | 1801.28 |
| `expect_column_distinct_values_to_contain_set` | PASS | ERROR | NO | 16088.68 | 1401.88 | 817.79 |
| `expect_column_distinct_values_to_equal_set` | PASS | ERROR | NO | 18749.05 | 3514.44 | 2781.27 |
| `expect_column_unique_value_count_to_be_between` | PASS | PASS | yes | 18159.56 | 2116.5 | 1607.46 |
| `expect_column_min_to_be_between` | ERROR | ERROR | yes | 21283.06 | 11721.45 | 11216.54 |
| `expect_column_max_to_be_between` | ERROR | ERROR | yes | 18618.42 | 2916.75 | 2419.36 |

**Overall parity:** FAIL — see mismatches above

```json
[
  {
    "expectation": "expect_column_values_to_match_like_pattern",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 59910.63,
    "spark_total_ms": 31755.22,
    "spark_session_ms": 23027.64,
    "spark_load_ms": 8565.32,
    "spark_rule_ms": 162.0
  },
  {
    "expectation": "expect_column_values_to_match_like_pattern_list",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 27850.29,
    "spark_total_ms": 709.17,
    "spark_session_ms": 0.03,
    "spark_load_ms": 679.11,
    "spark_rule_ms": 30.01
  },
  {
    "expectation": "expect_column_values_to_not_match_like_pattern",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 23024.66,
    "spark_total_ms": 868.04,
    "spark_session_ms": 0.02,
    "spark_load_ms": 702.72,
    "spark_rule_ms": 165.24
  },
  {
    "expectation": "expect_column_values_to_not_match_like_pattern_list",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 14897.05,
    "spark_total_ms": 1531.37,
    "spark_session_ms": 0.02,
    "spark_load_ms": 1486.44,
    "spark_rule_ms": 44.88
  },
  {
    "expectation": "expect_column_distinct_values_to_be_in_set",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 16408.02,
    "spark_total_ms": 2344.75,
    "spark_session_ms": 0.02,
    "spark_load_ms": 543.42,
    "spark_rule_ms": 1801.28
  },
  {
    "expectation": "expect_column_distinct_values_to_contain_set",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 16088.68,
    "spark_total_ms": 1401.88,
    "spark_session_ms": 0.02,
    "spark_load_ms": 584.04,
    "spark_rule_ms": 817.79
  },
  {
    "expectation": "expect_column_distinct_values_to_equal_set",
    "sql_status": "PASS",
    "spark_status": "ERROR",
    "status_match": false,
    "sql_ms": 18749.05,
    "spark_total_ms": 3514.44,
    "spark_session_ms": 0.05,
    "spark_load_ms": 733.09,
    "spark_rule_ms": 2781.27
  },
  {
    "expectation": "expect_column_unique_value_count_to_be_between",
    "sql_status": "PASS",
    "spark_status": "PASS",
    "status_match": true,
    "sql_ms": 18159.56,
    "spark_total_ms": 2116.5,
    "spark_session_ms": 0.02,
    "spark_load_ms": 508.99,
    "spark_rule_ms": 1607.46
  },
  {
    "expectation": "expect_column_min_to_be_between",
    "sql_status": "ERROR",
    "spark_status": "ERROR",
    "status_match": true,
    "sql_ms": 21283.06,
    "spark_total_ms": 11721.45,
    "spark_session_ms": 0.02,
    "spark_load_ms": 504.86,
    "spark_rule_ms": 11216.54
  },
  {
    "expectation": "expect_column_max_to_be_between",
    "sql_status": "ERROR",
    "spark_status": "ERROR",
    "status_match": true,
    "sql_ms": 18618.42,
    "spark_total_ms": 2916.75,
    "spark_session_ms": 0.02,
    "spark_load_ms": 497.34,
    "spark_rule_ms": 2419.36
  }
]
```
