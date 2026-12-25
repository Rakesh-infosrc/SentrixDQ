# RUNNING History Status — Dependency Report

**Date:** 2026-06-24  
**Purpose:** Validate impact before changing `HistoryStatus.RUNNING` write behavior via `DQ_SKIP_RUNNING_HISTORY`.

## Summary

| Verdict | Detail |
|---------|--------|
| **Safe to gate behind flag** | Yes — default `DQ_SKIP_RUNNING_HISTORY=false` preserves current behavior |
| **UI hard-depends on RUNNING events** | **No** — manual runs use local React state; history shows latest event per rule |
| **Scheduler hard-depends on RUNNING** | **No** — scheduler does not branch on RUNNING status |
| **Stale RUNNING recovery exists** | Yes — 15-minute TTL auto-fails orphaned RUNNING rows |

## Producers (backend)

| Location | Behavior |
|----------|----------|
| `dq_runner.py:2925` | Writes `HistoryStatus.RUNNING` at start of each rule (non-fast-manual) |
| `dq_runner.py:3055` | Writes final SUCCESS/FAILED history after rule completes |
| `results_repository.py:417-421` | RUNNING → `save_execution_event("Rule execution started")` |
| `results_repository.py:422-426` | Final → `save_execution_event` with outcome message |

## Consumers (backend)

| Location | Uses RUNNING? | Impact if skipped |
|----------|---------------|-------------------|
| `results_repository.fetch_table_execution_history` | Yes — displays latest event; stale TTL at 15 min | Mid-run polls won't show in-progress rules until final event |
| `firestore_history_store._maybe_close_stale_running` | GCP only — closes stale RUNNING | Unchanged (legacy data) |
| `table_scheduler.py` | **No** | None |
| `routes_history.py` | Pass-through fetch | None beyond UI display |
| Audit service | **No RUNNING-specific logic** | None |

## Consumers (frontend)

| Location | Uses DQ RUNNING history? | Notes |
|----------|--------------------------|-------|
| `TablesRules.tsx` `runningRuleId` | **No** — local UI state during manual run | Unaffected |
| `HistoryTab.tsx` | Displays `running` if API returns it | Scheduled tables poll every 30s — may miss in-progress indicator when flag=true |
| `HistoryTimeline.tsx` | Yellow styling for `running` | Cosmetic only |
| `runStatusStyles.ts` | Normalizes `"running"` status | Ready for display if present |
| `GovernanceCenter.tsx` `runningDQ` | Local state, not history API | Unaffected |
| Catalog scan / lineage `running` | **Unrelated** — different domains | Unaffected |

## Read path semantics (Databricks)

`fetch_table_execution_history` selects **latest** `execution_events` row per `(run_id, rule_id)` ordered by `event_timestamp DESC`. When RUNNING is written first and final event later, **completed runs always show final status**. RUNNING is only visible if:

1. User polls history **during** an in-flight multi-rule table run, and  
2. That rule has not yet written its final event.

## Recommendation

- **Phase 1:** Ship `DQ_SKIP_RUNNING_HISTORY` default **`false`** (keep RUNNING writes).  
- **Before flipping default to `true`:** Validate scheduled-table Run History tab during long runs with stakeholders; confirm 30s poll UX is acceptable without per-rule RUNNING markers.  
- **Evidence required:** Manual test on scheduled table with 20+ rules; capture history API responses mid-run with flag on/off.

## Monitoring / audit

No alerting rules reference `execution_events.status = 'running'`. Stale RUNNING TTL is a **safety net** for crashed runs, not a monitoring signal.
