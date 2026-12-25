# DQ Persistence — Phase 2 Queue Design (Not Implemented)

**Status:** Design only — do not implement until Phase 1 is validated in production.

## Problem

Phase 1 removes per-rule Delta writes but bulk persistence at the end of each table run can still conflict when many tables on the **same Databricks connection** execute concurrently (~20 parallel runs observed `DELTA_CONCURRENT_APPEND` on `results.rule_results`).

## Target Architecture

```
ExecutionBundle
        ↓
Persistence Queue (per connection_id)
        ↓
One Worker Per Connection
        ↓
Delta Tables (results.*, config.*)
```

## Key Constraints

1. **One persistence worker per Databricks connection** — not one worker per table execution.
2. Workers **serialize** all Delta writes for their connection.
3. API remains **synchronous** from the caller’s perspective: `run_table_checks()` enqueues the bundle and waits on a per-run completion future (or runs inline when queue depth is 0).
4. Phase 1 `PersistenceWriter.persist(bundle)` becomes the **worker entry point** — no duplicate write logic.

## Components

| Component | Responsibility |
|-----------|----------------|
| `PersistenceQueueRegistry` | Map `connection_id` → `ConnectionPersistenceQueue` |
| `ConnectionPersistenceQueue` | `asyncio.Queue` or thread-safe queue of `(bundle, completion_event)` |
| `ConnectionPersistenceWorker` | Single thread/async task; calls `PersistenceWriter.persist()` |
| `enqueue_and_wait(bundle, timeout)` | Used by `run_table_checks` when `DQ_PERSISTENCE_QUEUE_ENABLED=true` |

## Lifecycle

1. Table run completes rule execution; `ExecutionBundle` is full.
2. `enqueue_and_wait(bundle)` pushes to connection queue.
3. Worker dequeues, runs `PersistenceWriter.persist(bundle)`, signals completion.
4. `run_table_checks` returns `TableRunResult` after worker success (or raises on timeout).
5. `post_run_queue` skips `persist_run` when `bulk_persist_completed` (unchanged from Phase 1).

## Failure Handling

- Worker logs and marks bundle failed; completion future receives exception.
- Optional dead-letter row in `control.persistence_failures` (future).
- Rollback: `DQ_PERSISTENCE_QUEUE_ENABLED=false` falls back to Phase 1 inline bulk persist.

## Metrics

- `dq_persistence_queue_depth{connection_id}`
- `dq_persistence_wait_ms`
- `dq_persistence_worker_active{connection_id}`

## Rollout

1. Ship Phase 1 bulk persist (current).
2. Add queue behind `DQ_PERSISTENCE_QUEUE_ENABLED=false` default.
3. Enable on staging with concurrency harness (`production_validation.py`).
4. Enable in production per connection or globally.
