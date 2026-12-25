# ADR-004: SQL Warehouse Results Optimization

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 4

## Problem statement

Results-layer upserts (`results_repository._merge_row`) still used DELETE+INSERT after control-plane MERGE in Phase 1.

## Current implementation

Per-row `_merge_row` for `rule_results`, `table_runs`, `execution_events`, `execution_metrics`, etc.

## Alternative solutions considered

1. **Spark writes immediately** — rejected until Decision Gate; see ADR-005.
2. **Multi-row INSERT only** — fast but poor idempotency on retries.
3. **MERGE per row + pooled connections** — chosen; matches control-plane pattern.

## Why the selected approach was chosen

Halves statements per result row; reuses Phase 1 pool. Warehouse ops review documents Photon/OPTIMIZE recommendations separately.

## Expected benefits

- ≤15 SQL statements per 10-rule run (target trajectory)
- Persistence share measurable for Decision Gate

## Expected drawbacks

- MERGE compile cost per row
- Ops tuning (OPTIMIZE/ZORDER) still required for production

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Delta conflict on concurrent runs | Medium | Idempotent keys by `execution_id` |
| MERGE plan regression | Low | EXPLAIN in ops review |

## Rollback strategy

`DQ_SQL_MERGE_ENABLED=false` on results path uses legacy DELETE+INSERT in `sql_client.merge_row`.
