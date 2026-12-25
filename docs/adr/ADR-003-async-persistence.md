# ADR-003: Async Persistence and Execution Lifecycle

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 3

## Problem statement

Synchronous `PersistenceWriter.persist()` blocked HTTP 200 after rule execution completed.

## Current implementation

Bulk persist at end of `run_table_checks` before return; post-run queue for dashboard/alerts.

## Alternative solutions considered

1. **Sync persist with faster MERGE only** — helps but API still blocked.
2. **Celery/Redis queue** — heavier ops footprint; deferred.
3. **In-process thread pool + lifecycle metadata** — chosen; aligns with existing `post_run_queue`.

## Why the selected approach was chosen

40–70% API latency reduction target; execute response carries full `TableRunResult`; history eventual within ~60s.

## Expected benefits

- API returns after `RULE_EXECUTION_COMPLETED`
- Retry with backoff; `FAILED` + `persist_error` surfaced
- Optional poll via `execution_lifecycle_state` on run metadata

## Expected drawbacks

- Eventual consistency for history tab
- Background failures after 200 response

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| History lag | Medium | Document poll contract; POST has full results |
| Persist failure | Medium | 3 retries; lifecycle `FAILED` |

## Rollback strategy

`DQ_PERSIST_ASYNC=false` restores synchronous persist.
