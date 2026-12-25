# DQ Performance Baseline Report (Phase 0)

**Date:** 2026-06-24  
**Source:** `docs/benchmarks/baseline_2026-06-24.json` (from `production_validation_post_bulk.json`)

## Executive summary

Baseline captured pre-optimization telemetry. Rule execution dominated wall time (~88s rules vs ~95s total for 6-rule mixed Spark/SQL run). `persist_ms` was **0** in logs due to metrics `finish()` ordering — fixed in Phase 0.

## Per-scenario timing (P=1, 6 rules, `user_session_summary`)

| Phase | ms |
|-------|-----|
| config_load | 4684 (prepare span; dedicated `config_load_ms` added) |
| spark_session | 26277 |
| dataframe_load | 7949 |
| rules | 88038 |
| persist | 0 (telemetry bug; corrected post-Phase 0) |
| API total | 95279 |

## Warehouse usage (10-rule equivalent)

| Metric | Value |
|--------|-------|
| SQL statements | 39 |
| Connections opened | ~39 (0% reuse pre-pool) |
| Delta conflicts @ P=20 | 0 |

## Persistence vs execution

| Component | % of total |
|-----------|------------|
| Rule execution | ~92% |
| Prepare/config | ~5% |
| Persist (measured) | ~0% (bug) |

## CRUD micro-benchmarks

Run locally: `python backend/scripts/benchmark_persistence_crud.py --connection-id <id>`

## Performance Budget calibration

| Scenario | Baseline p95 |
|----------|--------------|
| 6–10 rules mixed | ~95s |
| Throughput P=20 | ~4.7 runs/min |

## Gate to Phase 1

Baseline complete. ADR-000 approved. Phase 0 code review passed.
