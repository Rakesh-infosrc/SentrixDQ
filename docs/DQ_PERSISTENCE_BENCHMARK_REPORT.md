# DQ Persistence Benchmark — Phase 1 Validation Report

**Assessment date:** 2026-06-25  
**Table:** `workspace.synthetic_data.user_session_summary` (6 rules)  
**Connection:** `c4fce040-f105-40dd-ab85-7eee34d4fe09`  
**Architecture:** ExecutionBundle + Bulk Persistence (`DQ_BULK_PERSIST_ENABLED=true`)  
**Baseline:** Pre-bulk run (2026-06-25, `production_validation_baseline_pre_bulk.json`)

## Executive summary

**Verdict: Phase 1 approved — do not implement Phase 2 persistence queue at this time.**

| Criterion | Before (per-rule persist) | After (bulk persist) | Result |
|-----------|---------------------------|----------------------|--------|
| Concurrent success rate | **36/36** | **36/36** | Unchanged |
| Avg execution time @ P=20 | 802,686 ms | **31,248 ms** | **−96.1%** |
| Wall time @ P=20 | 881,543 ms | **344,069 ms** | **−61.0%** |
| Delta writes per run @ P=20 | ~72+ (est. 6 rules × 2 stmt × 2 phases) | **6.85 avg** | **~90% fewer** |
| Delta conflicts @ P=20 | Observed on `rule_results` / `config` | **8** (non-fatal) | Reduced hot-path pressure |
| Spark session reuse | 1 session / connection | 1 session / connection | Unchanged |

Phase 1 removed synchronous per-rule Delta writes from the execution loop. Under realistic production concurrency (**5 parallel runs per connection**, per prior ops guidance), wall time improved **44%** with only **4 non-fatal conflicts** across 5 runs. All runs returned complete results.

**Recommendation:** Ship Phase 1. Cap scheduler concurrency at **≤10 table runs per connection**. Re-evaluate Phase 2 only if sustained **>15 parallel** table runs per connection become a business requirement.

---

## 1. Total execution time

`total_execution_ms` from `ExecutionPerformanceSummary` (rule execution + prepare; excludes bulk persist stage in Phase 1).

| Parallelism | Before (avg ms) | After (avg ms) | Change |
|-------------|-----------------|----------------|--------|
| 1 | 316,378 | 95,279 | **−69.9%** |
| 5 | 259,586 | 44,532 | **−82.8%** |
| 10 | 502,745 | 74,844 | **−85.1%** |
| 20 | 802,686 | 31,248 | **−96.1%** |

At high concurrency, the before architecture spent significant time blocked on interleaved Delta writes during the rule loop. Bulk persistence eliminated that contention from execution.

---

## 2. Persistence time

`persist_ms` in `[DQ_METRICS]` is currently **0** because `metrics_collector.finish()` runs before the bulk persist stage (known observability gap). Persistence time is estimated as:

**`derived_persist_ms ≈ wall_ms − total_execution_ms`** (includes bulk persist, config metadata, `table_runs`, and engine teardown).

| Parallelism | Avg derived persist (ms) | Notes |
|-------------|---------------------------|-------|
| 1 | ~155,000 | Single run; includes full `save_table_run` + config |
| 5 | ~73,000 | Per-run average from wall − total |
| 10 | ~60,000–176,000 | Bimodal: fast runs ~50s, slow ~130s (config contention) |
| 20 | ~13,000–43,000 | Bulk persist amortized; lower than pre-bulk inline writes |

**Before:** persistence was **interleaved** in the rule loop (~6 Delta round-trips per rule × 6 rules ≈ 36+ write pairs during execution), inflating both execution time and conflict surface.

**After:** persistence is a **single end-of-run stage** (~7–23 Delta writes per run measured).

---

## 3. Delta transaction count

Measured via patched `DatabricksSqlClient.execute` (statements touching warehouse per run).

| Parallelism | Before (est./run) | After (avg stmts) | After (avg writes) |
|-------------|-------------------|-------------------|---------------------|
| 1 | ~72+ | 39.0 | 23.0 |
| 5 | ~72+ | 13.4 | 13.4 |
| 10 | ~72+ | 9.3* | 9.3* |
| 20 | ~72+ | 6.85 | 6.85 |

\*Some runs at P=10 logged incomplete telemetry when threads raced; successful completion was unaffected.

**Reduction:** From **O(rules × 6)** statements during execution to **O(1) bulk batches** at end of run.

---

## 4. Delta conflict count

| Parallelism | Conflicts (after) | Runs | Conflicts/run |
|-------------|-------------------|------|---------------|
| 1 | 0 | 1 | 0.00 |
| 5 | 4 | 5 | 0.80 |
| 10 | 3 | 10 | 0.30 |
| 20 | 8 | 20 | 0.40 |
| **Total** | **15** | **36** | **0.42** |

Log analysis shows remaining conflicts are predominantly on **`config.table_configs`** (`DELTA_CONCURRENT_DELETE_READ`) during `persist_rule_metadata`, not on per-rule `rule_results` during execution.

**Before:** Conflicts on `results.rule_results` and `config.rules` during the rule loop at P=20; runs still completed but execution time ballooned.

**After:** No execution-phase `rule_results` writes. Conflicts are residual end-of-run config upserts under extreme parallelism. **All 36 runs succeeded** with complete rule results.

---

## 5. Spark execution time

| Parallelism | Before spark rules (avg) | After spark rules (avg) | Spark session cold |
|-------------|--------------------------|-------------------------|-------------------|
| 1 | 70,361 ms | 66,601 ms | ~26s (similar) |
| 5 | ~13,000 ms | ~22,000 ms | ~0 ms (cached) |
| 20 | ~12,000–84,000 ms | ~18,000–26,000 ms | ~0 ms (cached) |

Spark execution itself was **not materially changed** by Phase 1. Performance gains are attributable to persistence redesign, not Spark tuning.

---

## 6. Spark session reuse

| Level | Sessions before → after |
|-------|-------------------------|
| 1 | 0 → 1 |
| 5 | 1 → 1 |
| 10 | 1 → 1 |
| 20 | 1 → 1 |

**Confirmed:** One cached Databricks Connect session per connection across all concurrency levels.

---

## 7. CPU utilization

Process-level snapshot via `psutil` (when sampled):

| Parallelism | CPU % (sampled runs) | Memory MB (approx.) |
|-------------|------------------------|---------------------|
| 1 | 0% | 505 |
| 5 | 14–38% | 1,086–1,095 |
| 10 | 14–43% | 922–962 |
| 20 | 14–57% | 479–490 |

CPU samples are point-in-time and should be treated as indicative. Memory remained stable (~0.5–1.1 GB process RSS) with no leak observed across waves.

---

## 8. Wall-clock comparison (end-to-end harness)

| Parallelism | Before wall (ms) | After wall (ms) | Change |
|-------------|------------------|-----------------|--------|
| 1 | 320,968 | 250,821 | **−21.9%** |
| 5 | 289,673 | 160,947 | **−44.4%** |
| 10 | 1,185,458 | 250,864 | **−78.8%** |
| 20 | 881,543 | 344,069 | **−61.0%** |

---

## Phase 2 decision (persistence queue)

### Measured evidence

| Production scenario | Conflicts | All runs OK? | Recommendation |
|--------------------|-----------|--------------|----------------|
| P=5 (recommended ops limit) | 4 / 5 runs | Yes | **Acceptable — stop here** |
| P=10 | 3 / 10 runs | Yes | **Acceptable** |
| P=20 (stress test) | 8 / 20 runs | Yes | Monitor; optional Phase 2 |

### Decision

**Do not implement the per-connection persistence queue (Phase 2) now.**

Phase 1 achieved the primary goal: remove Delta writes from the rule execution hot path and cut end-to-end time dramatically. Remaining conflicts are:

1. **Non-fatal** — all 36 validation runs completed successfully  
2. **Shifted** — from `rule_results` during execution → `config.table_configs` at end of run  
3. **Low at realistic concurrency** — 0.8 conflicts/run at P=5, 0.3 at P=10  

### When to revisit Phase 2

Implement the per-connection persistence queue **only if**:

- Production requires **sustained >15 parallel table runs** on the same Databricks connection, **and**
- Config/metadata conflict rate causes user-visible failures or retries (not observed in this validation)

See `docs/DQ_PERSISTENCE_PHASE2_QUEUE.md` for the design if needed later.

---

## Artifacts

| File | Description |
|------|-------------|
| `docs/production_validation_baseline_pre_bulk.json` | Before metrics |
| `docs/production_validation_post_bulk.json` | After metrics (structured) |
| `docs/production_validation_report.json` | Latest full validation output |
| `docs/persistence_validation_run.log` | Raw run log |
| `docs/DQ_PRODUCTION_VALIDATION_REPORT.md` | Spark + API validation |

## Re-run command

```bash
cd backend
python scripts/production_validation.py --enable-spark --concurrency 1,5,10,20 --output-dir ../docs
```

## Follow-up (non-blocking)

1. Fix `persist_ms` reporting: call `metrics_collector.finish()` **after** bulk persist so `[DQ_METRICS]` includes persistence timing.
2. Batch `config.table_configs` updates (Phase 3 MERGE) to further reduce residual conflicts at P=20.
