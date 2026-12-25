# Databricks Spark Migration Readiness Report

**Table validated:** `workspace.synthetic_data.user_video_stream_split_hb`  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  
**Assessment date:** 2026-06-24  

## Executive summary

**Recommendation: Do not change default yet** — resolve Phase 2e parity gaps first.

## Migration coverage

| Category | Count |
|---|---:|
| Spark-migrated GE expectations | 27 |
| Permanent SQL (QueryExpectations) | 1 |
| Deferred statistical / distribution | 6 |
| Remaining SQL-only GE (registry) | 7 |

### Spark-migrated expectations (27)

- `expect_column_distinct_values_to_be_in_set`
- `expect_column_distinct_values_to_contain_set`
- `expect_column_distinct_values_to_equal_set`
- `expect_column_max_to_be_between`
- `expect_column_min_to_be_between`
- `expect_column_to_exist`
- `expect_column_unique_value_count_to_be_between`
- `expect_column_value_lengths_to_be_between`
- `expect_column_value_lengths_to_equal`
- `expect_column_values_to_be_between`
- `expect_column_values_to_be_in_set`
- `expect_column_values_to_be_in_type_list`
- `expect_column_values_to_be_null`
- `expect_column_values_to_be_of_type`
- `expect_column_values_to_be_unique`
- `expect_column_values_to_match_like_pattern`
- `expect_column_values_to_match_like_pattern_list`
- `expect_column_values_to_match_regex`
- `expect_column_values_to_match_regex_list`
- `expect_column_values_to_not_be_null`
- `expect_column_values_to_not_match_like_pattern`
- `expect_column_values_to_not_match_like_pattern_list`
- `expect_column_values_to_not_match_regex`
- `expect_column_values_to_not_match_regex_list`
- `expect_table_column_count_to_be_between`
- `expect_table_row_count_to_be_between`
- `expect_table_row_count_to_equal`

### Permanent SQL

- `QueryExpectations`

### Deferred (stay on SQL)

- `expect_column_kl_divergence_to_be_less_than`
- `expect_column_mean_to_be_between`
- `expect_column_median_to_be_between`
- `expect_column_stdev_to_be_between`
- `expect_column_sum_to_be_between`
- `expect_column_z_scores_to_be_less_than`

### Remaining SQL-only GE

- `expect_column_pair_values_A_to_be_greater_than_B`
- `expect_column_proportion_of_non_null_values_to_be_between`
- `expect_multicolumn_sum_to_equal`
- `expect_select_column_values_to_be_unique_within_record`
- `expect_table_column_count_to_equal`
- `expect_table_columns_to_match_ordered_list`
- `expect_table_columns_to_match_set`

## Result parity (Phase 2e)

**Status:** FAIL (3/10 expectations)

## Benchmark summary

| Batch | Rules | SQL ms | Spark ms | Speedup | Parity |
|---|---:|---:|---:|---:|---|
| like | 4 | 74574.96 | 3454.58 | 21.6x | 0/4 |
| distinct-value | 4 | 95734.41 | 36689.12 | 2.6x | 1/4 |
| min/max-aggregate | 2 | 38123.3 | 5867.99 | 6.5x | 2/2 |

### Rule-group scaling

| Rules | SQL ms | Spark ms | Faster |
|---:|---:|---:|---|
| 1 | 2035.38 | 524.61 | spark |
| 5 | 14990.2 | 11353.41 | spark |
| 10 | 65526.78 | 20799.81 | spark |
| 25 | 315880.85 | 42767.74 | spark |
| 50 | 805702.53 | 36688569.27 | sql |

**Break-even:** ~1 rules per table run (cold Spark session).

## Production rollout strategy

1. Set `DQ_SPARK_EXECUTION_ENABLED=true` in production `.env` for Databricks connections.
2. Set `DQ_SPARK_RULE_ALLOWLIST` to the full migrated set (27 expectations).
3. Keep `DQ_SPARK_FALLBACK_SQL=true` — Spark errors retry on SQL Warehouse.
4. Route all rules for a table through one `SparkRunContext` per run (session reuse).
5. Tables with **<5 rules** may stay on SQL unless session is already warm.
6. Never route `QueryExpectations` or custom SQL to Spark.
7. Monitor `execution_route` in rule results (`spark`, `sql`, `spark_fallback_sql`).

## Recommended default execution engine

| Keep `execution_engine=sql` until parity PASS |
