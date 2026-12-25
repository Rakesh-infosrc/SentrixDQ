# Phase 2e Spark vs SQL Benchmark

**Table:** `workspace.synthetic_data.user_video_stream_split_hb`  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  
**Migrated expectations:** 27  

## Datatype / length / regex batch comparison

| Batch | Rules | SQL total ms | Spark total ms | Spark rules ms | Delta ms | Faster | Parity |
|---|---:|---:|---:|---:|---:|---|---:|
| like | 4 | 74574.96 | 3454.58 | 2917.74 | -71120.38 | spark | 0/4 |
| distinct-value | 4 | 95734.41 | 36689.12 | 36179.05 | -59045.29 | spark | 1/4 |
| min/max-aggregate | 2 | 38123.3 | 5867.99 | 5171.31 | -32255.31 | spark | 2/2 |

## Rule-group scaling (break-even analysis)

| Rules | SQL total ms | Spark total ms | Spark session ms | Spark load ms | Spark rules ms | Delta ms | Faster |
|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 2035.38 | 524.61 | 0.02 | 470.36 | 54.22 | -1510.77 | spark |
| 5 | 14990.2 | 11353.41 | 0.03 | 498.51 | 10854.85 | -3636.79 | spark |
| 10 | 65526.78 | 20799.81 | 0.03 | 705.28 | 20094.48 | -44726.97 | spark |
| 25 | 315880.85 | 42767.74 | 0.1 | 1277.94 | 41489.63 | -273113.11 | spark |
| 50 | 805702.53 | 36688569.27 | 0.03 | 24087.3 | 36664481.91 | 35882866.74 | sql |

## Recommendation

Spark total time becomes faster at approximately **1 rules** on this table/run (including session + DataFrame load for a cold Spark run).

## Raw JSON

```json
{
  "table": "workspace.synthetic_data.user_video_stream_split_hb",
  "connection_id": "c4fce040-f105-40dd-ab85-7eee34d4fe09",
  "migrated_expectations": [
    "expect_column_distinct_values_to_be_in_set",
    "expect_column_distinct_values_to_contain_set",
    "expect_column_distinct_values_to_equal_set",
    "expect_column_max_to_be_between",
    "expect_column_min_to_be_between",
    "expect_column_to_exist",
    "expect_column_unique_value_count_to_be_between",
    "expect_column_value_lengths_to_be_between",
    "expect_column_value_lengths_to_equal",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_be_in_type_list",
    "expect_column_values_to_be_null",
    "expect_column_values_to_be_of_type",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_match_like_pattern",
    "expect_column_values_to_match_like_pattern_list",
    "expect_column_values_to_match_regex",
    "expect_column_values_to_match_regex_list",
    "expect_column_values_to_not_be_null",
    "expect_column_values_to_not_match_like_pattern",
    "expect_column_values_to_not_match_like_pattern_list",
    "expect_column_values_to_not_match_regex",
    "expect_column_values_to_not_match_regex_list",
    "expect_table_column_count_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_table_row_count_to_equal"
  ],
  "parity": [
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
  ],
  "groups": [
    {
      "rule_count": 1,
      "sql_total_ms": 2035.38,
      "spark_total_ms": 524.61,
      "spark_session_ms": 0.02,
      "spark_dataframe_load_ms": 470.36,
      "spark_session_load_ms": 470.39,
      "spark_rules_ms": 54.22,
      "delta_ms": -1510.77,
      "faster_engine": "spark",
      "sql_statuses": [
        "PASS"
      ],
      "spark_statuses": [
        "PASS"
      ],
      "status_match_count": 1
    },
    {
      "rule_count": 5,
      "sql_total_ms": 14990.2,
      "spark_total_ms": 11353.41,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 498.51,
      "spark_session_load_ms": 498.56,
      "spark_rules_ms": 10854.85,
      "delta_ms": -3636.79,
      "faster_engine": "spark",
      "sql_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS"
      ],
      "spark_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS"
      ],
      "status_match_count": 5
    },
    {
      "rule_count": 10,
      "sql_total_ms": 65526.78,
      "spark_total_ms": 20799.81,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 705.28,
      "spark_session_load_ms": 705.33,
      "spark_rules_ms": 20094.48,
      "delta_ms": -44726.97,
      "faster_engine": "spark",
      "sql_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS"
      ],
      "spark_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS"
      ],
      "status_match_count": 10
    },
    {
      "rule_count": 25,
      "sql_total_ms": 315880.85,
      "spark_total_ms": 42767.74,
      "spark_session_ms": 0.1,
      "spark_dataframe_load_ms": 1277.94,
      "spark_session_load_ms": 1278.11,
      "spark_rules_ms": 41489.63,
      "delta_ms": -273113.11,
      "faster_engine": "spark",
      "sql_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS"
      ],
      "spark_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "PASS"
      ],
      "status_match_count": 18
    },
    {
      "rule_count": 50,
      "sql_total_ms": 805702.53,
      "spark_total_ms": 36688569.27,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 24087.3,
      "spark_session_load_ms": 24087.36,
      "spark_rules_ms": 36664481.91,
      "delta_ms": 35882866.74,
      "faster_engine": "sql",
      "sql_statuses": [
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "ERROR",
        "ERROR",
        "PASS",
        "PASS",
        "PASS",
        "FAIL",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS"
      ],
      "spark_statuses": [
        "PASS",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR",
        "ERROR"
      ],
      "status_match_count": 3
    }
  ],
  "category_batches": [
    {
      "label": "like",
      "rule_count": 4,
      "sql_total_ms": 74574.96,
      "spark_total_ms": 3454.58,
      "spark_session_ms": 0.02,
      "spark_dataframe_load_ms": 536.81,
      "spark_rules_ms": 2917.74,
      "delta_ms": -71120.38,
      "faster_engine": "spark",
      "status_match_count": 0,
      "per_rule": [
        {
          "expectation": "expect_column_values_to_match_like_pattern",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 15846.97,
          "spark_ms": 45.39
        },
        {
          "expectation": "expect_column_values_to_match_like_pattern_list",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 19948.32,
          "spark_ms": 38.4
        },
        {
          "expectation": "expect_column_values_to_not_match_like_pattern",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 21241.75,
          "spark_ms": 23.52
        },
        {
          "expectation": "expect_column_values_to_not_match_like_pattern_list",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 17537.83,
          "spark_ms": 2810.37
        }
      ]
    },
    {
      "label": "distinct-value",
      "rule_count": 4,
      "sql_total_ms": 95734.41,
      "spark_total_ms": 36689.12,
      "spark_session_ms": 0.03,
      "spark_dataframe_load_ms": 510.03,
      "spark_rules_ms": 36179.05,
      "delta_ms": -59045.29,
      "faster_engine": "spark",
      "status_match_count": 1,
      "per_rule": [
        {
          "expectation": "expect_column_distinct_values_to_be_in_set",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 38014.97,
          "spark_ms": 30266.71
        },
        {
          "expectation": "expect_column_distinct_values_to_contain_set",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 18307.32,
          "spark_ms": 889.35
        },
        {
          "expectation": "expect_column_distinct_values_to_equal_set",
          "sql_status": "PASS",
          "spark_status": "ERROR",
          "sql_ms": 19013.61,
          "spark_ms": 2522.89
        },
        {
          "expectation": "expect_column_unique_value_count_to_be_between",
          "sql_status": "PASS",
          "spark_status": "PASS",
          "sql_ms": 20398.45,
          "spark_ms": 2500.06
        }
      ]
    },
    {
      "label": "min/max-aggregate",
      "rule_count": 2,
      "sql_total_ms": 38123.3,
      "spark_total_ms": 5867.99,
      "spark_session_ms": 0.02,
      "spark_dataframe_load_ms": 696.61,
      "spark_rules_ms": 5171.31,
      "delta_ms": -32255.31,
      "faster_engine": "spark",
      "status_match_count": 2,
      "per_rule": [
        {
          "expectation": "expect_column_min_to_be_between",
          "sql_status": "ERROR",
          "spark_status": "ERROR",
          "sql_ms": 18236.93,
          "spark_ms": 2802.12
        },
        {
          "expectation": "expect_column_max_to_be_between",
          "sql_status": "ERROR",
          "spark_status": "ERROR",
          "sql_ms": 19886.33,
          "spark_ms": 2369.11
        }
      ]
    }
  ],
  "recommendation": "Spark total time becomes faster at approximately **1 rules** on this table/run (including session + DataFrame load for a cold Spark run)."
}
```
