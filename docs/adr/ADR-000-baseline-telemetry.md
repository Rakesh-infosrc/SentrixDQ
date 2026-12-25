# ADR-000: Baseline Telemetry Instrumentation

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 0

## Problem statement

Phase 0 benchmarks could not attribute wall time to persistence, config load, or warehouse usage. `persist_ms` was always 0 because `metrics_collector.finish()` ran before bulk persist.

## Current implementation

- `ExecutionMetricsCollector` in `run_metrics.py` tracks prepare/rules/persist phases
- `DatabricksSqlClient` opened a new warehouse connection per statement with no counters
- `[DQ_METRICS]` logged before persist completed in `dq_runner.py`

## Alternative solutions considered

1. **External APM only (Datadog/OpenTelemetry)** — rich traces but no repo-local benchmark artifacts; rejected for Phase 0 gate.
2. **Log parsing only** — no structured counters; fragile; rejected.
3. **In-process counters + fix phase ordering** — chosen; low risk, feeds dashboard script.

## Why the selected approach was chosen

Instrumentation-only change with no behavior impact. Enables Performance Budget calibration and Decision Gate after Phase 4.

## Expected benefits

- Accurate `persist_ms`, `config_load_ms`, warehouse connection/statement counts in `[DQ_METRICS]`
- Reproducible `docs/benchmarks/*.json` inputs for dashboard updates

## Expected drawbacks

- Small overhead from counters and extra log fields
- Warehouse telemetry is thread-local; parallel runs need per-request binding

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Metrics ordering regression | Medium | Unit tests; finish() after persist |
| Secret leakage in SQL logs | Low | DEBUG-only statement logging |

## Rollback strategy

Revert `dq_runner.py`, `run_metrics.py`, `warehouse_telemetry.py` commits. No schema changes.
