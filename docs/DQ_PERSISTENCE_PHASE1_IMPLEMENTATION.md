# DQ Persistence — Phase 1 Implementation Report

**Status:** Implemented  
**Flag:** `DQ_BULK_PERSIST_ENABLED` (default `true`)

## Summary

Rule execution no longer performs synchronous per-rule Delta writes. Artifacts are collected in an `ExecutionBundle` during `run_table_checks()` and persisted in one bulk stage via `PersistenceWriter.persist(bundle)`.

## New Files

| File | Purpose |
|------|---------|
| `backend/app/services/persistence/bundle.py` | `ExecutionBundle`, `ExecutionInfo`, `FailedSampleBatch` |
| `backend/app/services/persistence/writer.py` | `PersistenceWriter`, deferred flush helpers |
| `backend/app/services/persistence/metadata.py` | Config rule metadata updates |
| `backend/tests/test_execution_bundle.py` | Bundle unit tests |
| `backend/tests/test_bulk_persistence.py` | Bulk repository + writer tests |
| `backend/tests/test_run_table_checks_bulk_persist.py` | Integration-style dq_runner test |
| `docs/DQ_PERSISTENCE_PHASE2_QUEUE.md` | Phase 2 queue design (not implemented) |

## Modified Files

| File | Change |
|------|--------|
| `backend/app/services/dq_runner.py` | Bundle collection; bulk persist at end |
| `backend/app/providers/databricks/results_repository.py` | `save_*_bulk` methods |
| `backend/app/providers/databricks/legacy/results_store.py` | `persist_delta=False` for blob-only samples |
| `backend/app/services/results_store.py` | Skip `persist_run` when `bulk_persist_completed` |
| `backend/app/api/routes_rule_execution.py` | Deferred bundle flush; skip duplicate persists |
| `backend/app/domain/schemas.py` | `bulk_persist_completed`, `deferred_bundle` |
| `backend/app/core/config.py` | `DQ_BULK_PERSIST_ENABLED` |
| `backend/.env.example` | Document flag |

## ExecutionBundle Design

```
ExecutionBundle
├── execution_info (execution_id, ts, datasource, table, connection, run_mode)
├── table_config
├── history_entries[]        → bulk execution_events
├── rule_execution_results[] → bulk rule_results
├── failed_samples[]         → bulk failed_samples
├── rule_results[]           → scoring + config metadata
└── table_run                → save_table_run (sync in Phase 1)
```

## Bulk Persistence Operations

| Operation | Implementation |
|-----------|----------------|
| `save_rule_results_bulk` | `DELETE WHERE execution_id = ?` + multi-row `INSERT` |
| `save_execution_events_bulk` | Multi-row `INSERT` (RUNNING + final events) |
| `save_failed_samples_bulk` | Multi-row `INSERT` |
| Config metadata | `persist_rule_metadata()` (unchanged, once per run) |
| Table run | `write_table_run()` → table_runs, score_history, metrics, table_summaries |

## Delta Transaction Count (Estimated)

For **N rules**, `skip_running_history=false`, Databricks platform:

| Phase | During rule loop | End of run (sync) | Post-run (async) |
|-------|------------------|-------------------|------------------|
| **Before** | ~6N (2+2+2 per rule: RUNNING event, final event, rule_result) | ~2 + config (~2+N) | ~10+ (table_runs, score, metrics, summary, snapshot) |
| **After Phase 1** | **0** | ~2 (rule_results) + ~1 (events) + ~0–2 (samples) + ~10 (table_run block) + config | snapshot invalidation only (~0 Delta if bulk completed) |

**Example N=10:** ~60+ loop statements → **0** loop; end-of-run **~15–18** statements vs **~70+** previously (excluding post-run duplicate table_summaries).

## Rollback Strategy

Set `DQ_BULK_PERSIST_ENABLED=false` in environment and restart API workers.

- `PersistenceWriter` falls back to per-row `save_history_entry` + `save_rule_result`.
- No schema changes required.
- Re-enable flag after fix without migration.

## Phase 3 Recommendations (Not Implemented)

Review DELETE+INSERT upserts in:

| Repository / table | Recommendation |
|--------------------|----------------|
| `rule_results` | Batch `MERGE` on `result_id` or partition-scoped append + compaction job |
| `execution_events` | Append-only INSERT (already bulk in Phase 1); avoid DELETE |
| `failed_samples` | Append-only INSERT; optional TTL cleanup |
| `table_runs` | `MERGE` on `run_id` |
| `config.table_configs` | `MERGE` on `(connection_id, table_name)` |
| `config.rules` | Batch `MERGE` on `rule_id` for partial updates |

Preserve correctness: latest-result queries use `ROW_NUMBER()` over `execution_ts` — append-only is safe if keys remain unique per run.

## Tests

```bash
cd backend
pytest tests/test_execution_bundle.py tests/test_bulk_persistence.py tests/test_run_table_checks_bulk_persist.py tests/test_databricks_results_repository.py tests/test_execute_table_persistence.py -q
```

## Benchmark

Re-run `backend/scripts/production_validation.py` with concurrency 1/5/10/20 and compare `total_execution_ms` and persistence-related log volume. Expect rule-loop time unchanged; total run time reduced when N is large; Delta conflicts may persist until Phase 2 queue.
