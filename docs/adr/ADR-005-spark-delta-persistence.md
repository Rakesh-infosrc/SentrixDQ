# ADR-005: Spark Delta Persistence (Conditional)

**Status:** Approved (conditional — not enabled by default)  
**Date:** 2026-06-24  
**Phase:** 5

## Problem statement

Decision Gate may show SQL persistence ≥10–15% of total wall time after Phases 1–4.

## Current implementation

All results via `DatabricksSqlClient` / `PersistenceWriter` SQL bulk path.

## Alternative solutions considered

1. **Additional Connect sessions for writes** — rejected; violates session budget.
2. **SQL-only forever** — preferred if gate passes.
3. **Reuse cached Connect session + Spark DataFrame writes** — implemented behind `DQ_SPARK_RESULT_PERSIST_ENABLED` (default false).

## Why the selected approach was chosen

Only justified when benchmarks prove SQL persist remains dominant; no extra Spark sessions.

## Expected benefits

- Potential reduction in warehouse round trips for large result sets

## Expected drawbacks

- UC write permissions, dual code paths, session lifecycle coupling

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Dual-path bugs | High | Default off; SQL fallback in `SparkDeltaWriter` |
| Extra session | High | Reuse `ConnectSessionManager` only |

## Rollback strategy

`DQ_SPARK_RESULT_PERSIST_ENABLED=false` (default).
