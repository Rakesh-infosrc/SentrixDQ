# DQ Persistence Layer — Technical Design (High-Concurrency)

**Status:** Design review (no implementation)  
**Context:** Spark execution is production-ready; Delta persistence is the new bottleneck.  
**Observed failure:** `DELTA_CONCURRENT_APPEND.WITH_PARTITION_HINT` on `results.rule_results` at ~20 concurrent table runs.

---

## 1. Current persistence flow diagram

### 1.1 End-to-end (today)

```mermaid
sequenceDiagram
    participant API as POST /execute/table
    participant DQ as dq_runner.run_table_checks
    participant Spark as Spark/SQL engines
    participant Hist as save_history_entry
    participant RR as save_rule_result
    participant CFG as save_table_config
    participant BG as post_run_queue (async)
    participant Delta as Delta (results.*, config.*)

    API->>DQ: ExecutionRequest
    loop For each rule (N)
        DQ->>Hist: RUNNING event (optional)
        Hist->>Delta: DELETE+INSERT execution_events
        DQ->>Spark: execute rule
        Spark-->>DQ: RuleResult (memory)
        DQ->>Hist: SUCCESS/FAIL event
        Hist->>Delta: DELETE+INSERT execution_events
        DQ->>RR: save_rule_result
        RR->>Delta: DELETE+INSERT rule_results
        opt FAIL + enable_s3_history
            DQ->>Delta: DELETE+INSERT failed_samples
        end
    end
    DQ->>CFG: _persist_rule_metadata (all rules)
    CFG->>Delta: DELETE+INSERT table_configs
    CFG->>Delta: DELETE config.rules + N× upsert rules
    DQ-->>API: TableRunResult (in-memory)
    API->>BG: background tasks
    BG->>Delta: save_table_run (table_runs, score_history, metrics×K, table_summaries)
    BG->>Delta: upsert_latest_summary (duplicate table_summaries)
    BG->>Delta: incidents (alerts)
    BG-->>Delta: schedule drilldown snapshot refresh
```

### 1.2 Per-rule hot path (execution phase — synchronous)

```mermaid
flowchart TD
    A[Rule starts] --> B{skip_running_history?}
    B -- no --> C[execution_events RUNNING<br/>2 SQL statements]
    B -- yes --> D[Execute rule Spark/SQL]
    C --> D
    D --> E[execution_events final<br/>2 SQL statements]
    E --> F[rule_results upsert<br/>2 SQL statements]
    F --> G{FAIL + samples?}
    G -- yes --> H[failed_samples upsert<br/>2 SQL statements]
    G -- no --> I[Next rule]
    H --> I
```

### 1.3 Post-execution phase (partially async)

```mermaid
flowchart TD
    A[All rules done] --> B[_persist_rule_metadata]
    B --> C[config.table_configs upsert]
    B --> D[DELETE config.rules + N rule upserts]
    A --> E[Return TableRunResult to API]
    E --> F[post_run_queue]
    F --> G[save_table_run]
    G --> H[table_runs]
    G --> I[score_history]
    G --> J[execution_metrics × K keys]
    G --> K[table_summaries #1]
    F --> L[refresh_dashboard_summary]
    L --> M[table_summaries #2 DUPLICATE]
    F --> N[alerts → incidents]
    F --> O[snapshot invalidation / schedule refresh]
```

---

## 2. Delta write operations per execution

**Definition:** One **upsert** = `_merge_row` = `DELETE` + `INSERT` = **2 warehouse SQL statements** (typically 2 Delta transactions).

Assumptions: full table run, `DQ_SKIP_RUNNING_HISTORY=false`, Databricks platform, `is_fast_manual=false`, N enabled rules.

### 2.1 During rule loop (synchronous — blocks API response)

| Step | Per rule | × N rules |
|------|----------|-----------|
| `execution_events` RUNNING | 1 upsert (2 SQL) | 2N |
| `execution_events` final | 1 upsert (2 SQL) | 2N |
| `rule_results` | 1 upsert (2 SQL) | 2N |
| `failed_samples` (FAIL only) | 0–1 upsert | 0–F |

**Subtotal execution phase:** **6N SQL statements** (+ 2F for failures with samples)

| N rules | Upserts (execution) | SQL statements |
|--------:|--------------------:|---------------:|
| 1 | 3 | 6 |
| 10 | 30 | 60 |
| 50 | 150 | 300 |
| 100 | 300 | 600 |

With `DQ_SKIP_RUNNING_HISTORY=true`: **4N SQL statements** (2 upserts/rule).

### 2.2 Config metadata (end of `run_table_checks`, synchronous)

| Step | Count |
|------|------:|
| `config.table_configs` upsert | 1 upsert (2 SQL) |
| `config.rules` DELETE (full table scope) | 1 SQL |
| `config.rules` upsert per rule | N upserts (2N SQL) |

**Subtotal:** **(2N + 3) SQL statements** — scales with **all rules in config**, not just executed subset.

### 2.3 Post-run (`save_table_run` + dashboard sync)

| Target | Count (typical) |
|--------|----------------:|
| `results.table_runs` | 1 upsert |
| `results.score_history` | 1 upsert |
| `results.execution_metrics` | K upserts (K ≈ 5–20 from scores/metadata) |
| `results.table_summaries` | **2 upserts** (save_table_run + dashboard_sync duplicate) |
| `results.failed_samples` | 0 (already written in loop if enabled) |
| Incidents (alerts) | 0–F upserts |
| Drilldown snapshot | async schedule (not counted in run latency) |

**Subtotal post-run:** **~(2K + 8) SQL statements** (K ≈ 10 → ~28 statements)

### 2.4 Total estimates (full run, RUNNING history on)

| Rules (N) | Execution | Config | Post-run | **Total SQL stmts** | **Total upserts** |
|----------:|----------:|-------:|---------:|--------------------:|------------------:|
| 1 | 6 | 5 | ~28 | **~39** | **~20** |
| 10 | 60 | 23 | ~28 | **~111** | **~56** |
| 50 | 300 | 103 | ~28 | **~431** | **~216** |
| 100 | 600 | 203 | ~28 | **~831** | **~416** |

### 2.5 Answers to investigation questions

| Question | Answer |
|----------|--------|
| Write to Delta after every rule? | **Yes** — `rule_results` + `execution_events` (1–2×) per rule, synchronously inside the rule loop. |
| Multiple ops per table execution? | **Yes** — 6N+ execution writes, 2N+3 config writes, ~28 post-run writes. |
| Which Delta tables during execution? | `results.rule_results`, `results.execution_events`, optionally `results.failed_samples`, `config.table_configs`, `config.rules`. Post-run adds `table_runs`, `score_history`, `execution_metrics`, `table_summaries`. |
| Execution vs persistence coupled? | **Yes** — persistence is interleaved with rule execution; API waits for all per-rule writes + config update. |

---

## 3. Root cause analysis (production validation conflicts)

### 3.1 Primary cause: partition hot-spot + per-row upserts

`results.rule_results` is **partitioned by `result_date`** (`ddl.py`). All runs on the same calendar day target the **same partition**.

At **20 concurrent table runs × 6 rules**:
- **120+ concurrent upserts** into `rule_results` for partition `result_date=today`
- Each upsert = DELETE + INSERT → read/write conflict under optimistic concurrency
- Error: `DELTA_CONCURRENT_APPEND.WITH_PARTITION_HINT`

`results.table_runs` is partitioned by `run_date` — same hot-spot pattern at scale.

### 3.2 Secondary cause: config control-plane contention

`_persist_rule_metadata` → `write_table_config_delta`:
- `DELETE FROM config.rules WHERE connection_id=? AND table_name=?`
- Then **N individual rule merges**

20 concurrent runs on the **same table** (validation stress) or overlapping config reads produce:
- `DELTA_CONCURRENT_DELETE_READ.ROW_LEVEL_CHANGES` (observed in validation logs)

### 3.3 Tertiary causes

| Factor | Effect |
|--------|--------|
| DELETE+INSERT upsert pattern | Higher conflict rate than append-only or single MERGE |
| Duplicate `table_summaries` writes | 2× unnecessary transactions per run |
| Synchronous persistence in rule loop | Extends transaction window; API latency tied to N writes |
| No per-connection write serialization | Independent threads compete on same Delta tables |

### 3.4 What is NOT the root cause

- Spark execution engine (completed successfully before conflicts)
- SQL fallback routing
- Session reuse (validated: 1 session per connection)

---

## 4. Write classification matrix

| Write target | Trigger | Current timing | Classification | Target timing |
|--------------|---------|----------------|----------------|---------------|
| `results.rule_results` | per rule | sync in loop | **Batch** | once after all rules |
| `results.execution_events` RUNNING | per rule | sync in loop | **Defer** or drop | end of run / optional |
| `results.execution_events` final | per rule | sync in loop | **Batch** | once after all rules |
| `results.failed_samples` | per FAIL | sync in loop | **Batch** | end of run |
| `config.table_configs` + `config.rules` | end of run | sync | **Batch** (partial sync) | end of run; only changed rule_ids |
| `results.table_runs` | post_run | async* | **Batch** | single row after all rules |
| `results.score_history` | save_table_run | async | **Batch** | with table_runs |
| `results.execution_metrics` | save_table_run | async | **Batch** | one multi-row insert |
| `results.table_summaries` | save_table_run + dashboard | async | **Batch** | **once** per run |
| `incidents` (alerts) | post_run | async | **Async worker** | queue |
| `drilldown_snapshots` | invalidate/schedule | async | **Async worker** | coalesced refresh |
| `lineage_snapshots` | drilldown refresh | async | **Async worker** | unchanged |
| `anomaly results` | post_run | async | **Async worker** | unchanged |
| UC Volume artifacts | post_run | async | **Async worker** | optional |

\*Note: `persist_run` is async via FastAPI `BackgroundTasks`, but **per-rule writes still block** `run_table_checks` before the HTTP response.

---

## 5. Target architecture

### 5.1 Target execution flow

```mermaid
flowchart TD
    A[Table run starts] --> B[Prepare batch / Spark context]
    B --> C[Rule loop — execution only]
    C --> D[RuleResult in memory]
    D --> C
    C --> E[All rules complete]
    E --> F[Build PersistenceBundle]
    F --> G{sync persist or queue?}
    G -- Phase 1 --> H[Single bulk persist transaction]
    G -- Phase 2 --> I[Enqueue PersistenceJob]
    H --> J[Return TableRunResult]
    I --> J
    J --> K[Background: dashboard / alerts / snapshots]
```

### 5.2 `PersistenceBundle` (in-memory, per run)

```python
@dataclass
class PersistenceBundle:
    execution_id: UUID
    table_config: TableConfig
    rule_results: list[RuleResult]
    history_entries: list[RuleRunHistoryEntry]
    failed_samples: list[FailedSampleRecord]
    execution_performance: ExecutionPerformanceSummary | None
    rule_metadata_updates: list[dict]  # last_run / last_status only
```

---

## 6. Option A vs Option B

### Option A — Per-table bulk persistence (sync at end of run)

```
Execution → Memory → One bulk Delta write (per run) → Return API response
```

| Pros | Cons |
|------|------|
| Simple; minimal new infrastructure | API still waits for one large write |
| Large reduction in transaction count (N→1 for rule_results) | 20 concurrent runs still compete on same partition |
| Easy rollback via feature flag | Bulk INSERT still needs conflict handling |

**Best for:** Phase 1 — immediate 10–50× reduction in transactions per run.

### Option B — Background persistence queue

```
Execution → Memory → Queue → Worker → Delta (serialized or batched)
```

| Pros | Cons |
|------|------|
| API returns after execution only | Eventual consistency for dashboard/history |
| Worker can serialize per `connection_id` | Requires queue infra (Delta queue table / Redis) |
| Natural coalescing of dashboard writes | More moving parts; retry/DLQ design |
| Solves 20-way concurrency on same catalog | Must preserve "run completed" semantics for API |

**Best for:** Phase 2 — high scheduler concurrency across shared connection.

### Recommendation: **Hybrid A → B**

| Phase | Approach | Rationale |
|-------|----------|-----------|
| **Phase 1** | **Option A** — bulk persist at end of `run_table_checks` | Fixes per-rule write amplification; low risk; preserves synchronous API contract for rule results |
| **Phase 2** | **Option B** — queue for dashboard, alerts, snapshots, config | Execution API returns with in-memory `TableRunResult`; worker handles `table_summaries`, incidents, drilldown |
| **Phase 3** | Per-connection write **serialization** in worker | Prevents `DELTA_CONCURRENT_*` when scheduler fires 20 tables at once |

**Why not B alone first?** API and UI today expect rule results to exist immediately after `/execute/table` for manual runs. Option A maintains that while eliminating the dominant cost (6N writes → ~3 bulk operations).

**Why A alone is insufficient at 20+ concurrency?** Bulk writes reduce statements per run but concurrent runs still append to the same `result_date` partition. Option B's per-connection worker queue addresses cross-run contention.

---

## 7. Expected reduction in Delta transactions

| Scenario | Today (upserts) | After Phase 1 | After Phase 2 |
|----------|----------------:|--------------:|--------------:|
| N=10 rules | ~56 | ~8–12 | ~4 execution + async rest |
| N=50 rules | ~216 | ~8–12 | ~4 execution + async rest |
| N=100 rules | ~416 | ~8–12 | ~4 execution + async rest |
| 20 concurrent runs | ~1,120+ upserts overlapping | ~160–240 | ~80 + serialized worker |

**Phase 1 bulk operations (per run):**

1. `INSERT` multi-row `rule_results` (1 transaction)
2. `INSERT` multi-row `execution_events` (1 transaction) — or skip RUNNING events
3. `MERGE` `table_runs` (1 transaction)
4. `MERGE` `table_configs` + partial `config.rules` (1 + M merges, M = changed rules only)
5. Defer metrics/summary to post-run worker

**Estimated reduction:** **~90–95%** fewer Delta transactions during the execution-critical path for N≥10.

---

## 8. Estimated performance improvement

Based on production validation (~6 rules, ~320s total, persistence interleaved):

| Metric | Today (est.) | After Phase 1 | After Phase 2 |
|--------|-------------|---------------|---------------|
| Per-rule persist overhead | ~2–5s × N warehouse round-trips | 0 during loop | 0 during loop |
| End-of-run bulk persist | — | ~3–8s once | ~0 (queued) |
| API latency (N=50) | +100–250s persist in loop | +5–15s bulk | **execution only** |
| 20-way concurrent conflict rate | High | Medium | **Low** (serialized) |
| Dashboard freshness | Immediate | Immediate | +1–5s eventual |

**Conservative estimate:** 30–60% reduction in total table-run wall time for N≥10; API time dominated by execution again.

---

## 9. Rollback strategy

| Control | Purpose |
|---------|---------|
| `DQ_BULK_PERSIST_ENABLED=false` | Revert to per-rule `save_rule_result` / `save_history_entry` |
| `DQ_DEFER_POST_RUN_PERSIST=false` | Keep post-run inline |
| `DQ_SKIP_RUNNING_HISTORY=true` | Already reduces 33% of execution_events writes (keep as ops lever) |
| `DQ_SPARK_EXECUTION_ENABLED=false` | Unrelated Spark rollback (unchanged) |

Implementation: strategy pattern in `persistence/writer.py` — `InlinePersistenceWriter` (current) vs `BulkPersistenceWriter` (new). Default off until canary validation.

**Data safety:** Bulk writer uses same `execution_id`; idempotent re-persist deletes by `execution_id` before bulk insert (same as sqlite `persist_run` today).

---

## 10. File-by-file implementation plan

### Phase 1 — Bulk persist at end of execution (Option A)

| File | Change |
|------|--------|
| `backend/app/services/persistence/bundle.py` | **New** — `PersistenceBundle` dataclass |
| `backend/app/services/persistence/writer.py` | **New** — `PersistenceWriter` protocol + inline/bulk implementations |
| `backend/app/services/dq_runner.py` | Collect history + `RuleExecutionResult` in memory; remove per-rule `save_*` from loop; call `writer.flush(bundle)` in `finally` |
| `backend/app/providers/databricks/results_repository.py` | **Add** `save_rule_results_bulk()`, `save_execution_events_bulk()`, `insert_failed_samples_bulk()` using multi-row `INSERT` or `MERGE` |
| `backend/app/providers/databricks/control_plane_store.py` | **Add** `sync_rules_delta_partial(rule_ids)` — skip full-table DELETE when `rule_ids_to_sync` provided |
| `backend/app/services/config_store.py` | Pass `rule_ids_to_sync` from metadata updates |
| `backend/app/core/config.py` | `DQ_BULK_PERSIST_ENABLED`, `DQ_PERSIST_RUNNING_EVENTS` |
| `backend/tests/test_bulk_persistence.py` | **New** — assert 0 per-rule writes during loop; 1 bulk call at end |

### Phase 2 — Async post-run queue (Option B)

| File | Change |
|------|--------|
| `backend/app/services/persistence/queue.py` | **New** — enqueue `PersistenceJob` (connection_id, bundle ref or serialized payload) |
| `backend/app/services/persistence/worker.py` | **New** — single-thread per connection_id; processes jobs FIFO |
| `backend/app/services/post_run_queue.py` | Remove duplicate `table_summaries` write; delegate to worker |
| `backend/app/services/dashboard_sync_service.py` | Called only from worker; dedupe with `save_table_run` |
| `backend/app/api/routes_results.py` | Return `TableRunResult` before worker completes non-critical paths |
| `backend/app/providers/databricks/ddl.py` | Optional `results.persist_queue` table |

### Phase 3 — Delta write optimization

| File | Change |
|------|--------|
| `backend/app/providers/databricks/results_repository.py` | Replace DELETE+INSERT with native `MERGE` or `INSERT ... ON CONFLICT` pattern |
| `backend/app/providers/databricks/control_plane_store.py` | Same for config tables |
| `docs/production/MONITORING.md` | Add persist latency / conflict rate metrics |

### Tests & validation

| File | Purpose |
|------|---------|
| `backend/scripts/persistence_write_audit.py` | **New** — count SQL statements per run (before/after) |
| `backend/scripts/production_validation.py` | Re-run 20-way concurrency after Phase 1+2 |
| `docs/DQ_PRODUCTION_VALIDATION_REPORT.md` | Update with persist-phase metrics |

---

## 11. API contract preservation

| Requirement | How preserved |
|-------------|---------------|
| `TableRunResult` in HTTP response | Built in memory before any persist; unchanged shape |
| `execution_performance` summary | Attached to in-memory result + bulk metadata |
| Manual single-rule fast path | Keep `deferred_persistence` pattern; extend to bulk flush in background |
| SQL fallback | Execution-only change; no routing impact |
| History tab | Events written in bulk at end (Phase 1) or worker (Phase 2) — sub-second delay acceptable if documented |
| Rollback | Feature flag restores inline writer |

---

## 12. Open decisions (for review)

1. **Drop RUNNING events?** Saves 33% of `execution_events` writes; UI polling may rely on them — recommend `DQ_PERSIST_RUNNING_EVENTS=false` by default in bulk mode.
2. **Synchronous vs async rule_results for manual runs?** Recommend sync bulk flush even for manual (one INSERT, ~1s).
3. **Queue technology:** Delta `results.persist_jobs` table (no new infra) vs Redis (already optional in platform).
4. **Partition strategy:** Long-term consider `result_date` + `connection_id` clustering or unpartitioned `rule_results` with Z-order — out of scope for Phase 1.

---

## References

- `backend/app/services/dq_runner.py` — per-rule `save_history_entry` / `save_rule_result` (lines ~3195–3345)
- `backend/app/providers/databricks/results_repository.py` — `_merge_row` DELETE+INSERT (lines 168–178)
- `backend/app/providers/databricks/control_plane_store.py` — `write_table_config_delta` / `_sync_rules_delta`
- `docs/DQ_PRODUCTION_VALIDATION_REPORT.md` — 20/20 runs OK; Delta conflicts logged at persist
- `docs/production/OPERATIONAL_RUNBOOK.md` — scheduler concurrency guidance
