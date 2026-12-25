# Phase 2c Spark vs SQL Benchmark

**Table:** `workspace.synthetic_data.user_video_stream_split_hb` (450k rows)  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  
**Migrated expectations:** 9 (Phase 2b + 2c)  
**Run date:** 2026-06-24  

## Rule-group scaling (break-even analysis)

Each Spark run uses a **cold Connect session** (new session per group size). SQL runs use SQL Warehouse per rule with no cross-rule batching.

| Rules | SQL total ms | Spark total ms | Spark session ms | Spark load ms | Spark rules ms | Delta ms | Faster | Status parity |
|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | 1,861 | 9,462 | 3,778 | 496 | 5,189 | +7,601 | sql | 1/1 |
| 5 | 15,819 | 10,325 | 0 | 469 | 9,856 | −5,494 | **spark** | 5/5 |
| 10 | 84,640 | 17,737 | 0 | 809 | 16,927 | −66,904 | **spark** | 10/10 |
| 25 | 213,814 | 44,562 | 0 | 1,320 | 43,242 | −169,252 | **spark** | 25/25 |
| 50 | 388,309 | 88,202 | 0 | 1,323 | 86,879 | −300,107 | **spark** | 50/50 |

### Session reuse benefit

After the first rule in a Spark run, **Connect session cost drops to ~0 ms** (session reused). DataFrame load is **one-time per run** (~0.5–1.3 s for 450k rows). Per-rule Spark execution amortizes the load cost:

| Rules | Spark load ms (one-time) | Avg Spark rule ms | SQL avg rule ms | Spark advantage per rule |
|---:|---:|---:|---:|---|
| 1 | 496 | 5,189 | 1,861 | SQL wins (cold start) |
| 5 | 469 | 1,971 | 3,164 | Spark ~1.6× faster per rule |
| 10 | 809 | 1,693 | 8,464 | Spark ~5× faster per rule |
| 25 | 1,320 | 1,730 | 8,553 | Spark ~4.9× faster per rule |
| 50 | 1,323 | 1,738 | 7,766 | Spark ~4.5× faster per rule |

Cold Connect session (~3.8 s on first run) plus DataFrame load (~0.5 s) is the fixed overhead. **Break-even: ~5 rules** on this table when starting from a cold Spark session.

## Per-expectation parity (summary)

See [DQ_PHASE2C_PARITY_REPORT.md](./DQ_PHASE2C_PARITY_REPORT.md) for full per-rule results.

**Overall:** 9/9 expectations — SQL and Spark statuses match (PASS/FAIL aligned).

Notable performance wins (Spark total vs SQL, warm session):

| Expectation | SQL ms | Spark total ms |
|---|---:|---:|
| `expect_table_row_count_to_equal` | 11,150 | 1,173 |
| `expect_column_values_to_be_between` | 21,758 | 4,984 |
| `expect_column_values_to_be_in_set` | 18,433 | 2,902 |
| `expect_table_column_count_to_be_between` | 12,645 | 1,187 |

## Migration recommendation

**Continue migration** to Phase 2d (regex, datatype, statistical expectations) with these guardrails:

1. **Enable Spark for table runs with ≥5 rules** — break-even point on 450k-row benchmark table; smaller tables or single-rule ad-hoc checks should stay on SQL unless session is already warm.
2. **Keep SQL as default** — `DQ_SPARK_EXECUTION_ENABLED=false` until opt-in per environment; preserve `DQ_SPARK_FALLBACK_SQL=true`.
3. **Session reuse is critical** — route all rules for a table through one `SparkRunContext` per run (already implemented); do not create per-rule sessions.
4. **Result parity validated** — all 9 migrated expectations produce identical PASS/FAIL vs SQL Warehouse on live data.
5. **Next candidates** — regex and datatype checks (high volume in rule registry); defer custom SQL / QueryExpectations permanently on SQL path.

**Do not** enable Spark globally yet. Use allowlist + feature flag for tables with mixed rule sets until Phase 2d completes.

## Raw JSON (group scaling)

```json
{
  "table": "workspace.synthetic_data.user_video_stream_split_hb",
  "connection_id": "c4fce040-f105-40dd-ab85-7eee34d4fe09",
  "migrated_expectations": [
    "expect_column_to_exist",
    "expect_column_values_to_be_between",
    "expect_column_values_to_be_in_set",
    "expect_column_values_to_be_null",
    "expect_column_values_to_be_unique",
    "expect_column_values_to_not_be_null",
    "expect_table_column_count_to_be_between",
    "expect_table_row_count_to_be_between",
    "expect_table_row_count_to_equal"
  ],
  "groups": [
    {"rule_count": 1, "sql_total_ms": 1861.18, "spark_total_ms": 9462.35, "spark_session_ms": 3777.97, "spark_dataframe_load_ms": 495.52, "spark_rules_ms": 5188.81, "delta_ms": 7601.17, "faster_engine": "sql", "status_match_count": 1},
    {"rule_count": 5, "sql_total_ms": 15819.0, "spark_total_ms": 10325.27, "spark_session_ms": 0.03, "spark_dataframe_load_ms": 469.14, "spark_rules_ms": 9856.07, "delta_ms": -5493.73, "faster_engine": "spark", "status_match_count": 5},
    {"rule_count": 10, "sql_total_ms": 84640.49, "spark_total_ms": 17736.53, "spark_session_ms": 0.03, "spark_dataframe_load_ms": 809.01, "spark_rules_ms": 16927.47, "delta_ms": -66903.96, "faster_engine": "spark", "status_match_count": 10},
    {"rule_count": 25, "sql_total_ms": 213813.84, "spark_total_ms": 44561.99, "spark_session_ms": 0.03, "spark_dataframe_load_ms": 1319.77, "spark_rules_ms": 43242.18, "delta_ms": -169251.85, "faster_engine": "spark", "status_match_count": 25},
    {"rule_count": 50, "sql_total_ms": 388308.94, "spark_total_ms": 88201.66, "spark_session_ms": 0.04, "spark_dataframe_load_ms": 1322.8, "spark_rules_ms": 86878.81, "delta_ms": -300107.28, "faster_engine": "spark", "status_match_count": 50}
  ],
  "breakeven_rules": 5,
  "recommendation": "Continue migration to Phase 2d with allowlist + feature flag; enable Spark for table runs with >=5 rules."
}
```
