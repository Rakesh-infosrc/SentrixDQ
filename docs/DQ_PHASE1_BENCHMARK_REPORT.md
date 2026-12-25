# Phase 1 Performance Benchmark Report (Template)

**Status:** Pending live workspace run  
**Prerequisite:** `python scripts/benchmark_table_execution.py` against representative tables

## How to run

```powershell
cd backend
python scripts/benchmark_table_execution.py `
  --table <catalog.schema.table> `
  --connection-id <connection_id> `
  --iterations 5 `
  --output ../docs/DQ_PHASE1_BENCHMARK_RESULTS.json
```

Run **before** and **after** Phase 1 on the same tables:

| Table profile | Rule count | Notes |
|---------------|------------|-------|
| Small | ~10 | Smoke |
| Medium | ~50 | Typical |
| Large | ~100 | Scaling stress |

## Metrics to compare

| Metric | Source field | Expected Phase 1 delta |
|--------|--------------|------------------------|
| Total execution time | `total_ms` | Slight decrease (metadata cache) |
| API `/execute/table` latency | External stopwatch | **Decrease** (async post-run) |
| SQL Warehouse queries | `warehouse_sql_executes` | Unchanged (Spark is Phase 3) |
| DESCRIBE calls | `describe_calls` | **Decrease** (1 + optional EXTENDED vs 1+N type rules) |
| Result writes | `result_writes` | **~50% decrease** on API path (dedupe removed) |
| History writes | `history_writes` | Unchanged while `DQ_SKIP_RUNNING_HISTORY=false` |

## Results

_Fill after live benchmark:_

### Before Phase 1

| Table | rules | total_ms (mean) | describe_calls | sql_executes | result_writes | history_writes |
|-------|-------|-----------------|----------------|--------------|---------------|----------------|
| | | | | | | |

### After Phase 1

| Table | rules | total_ms (mean) | describe_calls | sql_executes | result_writes | history_writes |
|-------|-------|-----------------|----------------|--------------|---------------|----------------|
| | | | | | | |

## Sign-off

Phase 2 (Databricks Connect) blocked until this report is reviewed.
