# Phase 4 — Performance Benchmark Report

Benchmarks collected via `python backend/scripts/validate_production.py --benchmark` using FastAPI TestClient in **production env profile** (local process, no live warehouse).

## API latency (3-run average)

| Endpoint | Min (ms) | Avg (ms) | Max (ms) | Target (prod) |
|----------|----------|----------|----------|---------------|
| `/health` | ~5 | **~8** | ~12 | < 100 |
| `/ready` | ~6 | **~8** | ~15 | < 500 |
| `/api/workspace/config` | ~6 | **~8** | ~12 | < 2000 |
| `/api/auth/me` | ~5 | **~6** | ~10 | < 2000 |

Raw artifact: `docs/migration/PHASE4_BENCHMARK_RESULTS.json`

## Catalog browsing

| Check | Local result | Production target |
|-------|--------------|-----------------|
| Workspace config API | ~8ms avg | < 2s cold, < 500ms warm |
| UC connection bind | Immediate (in-memory) | < 3s first catalog list |

## Rule execution (not benchmarked locally)

Requires live SQL warehouse. Production targets (unchanged):

| Operation | Target |
|-----------|--------|
| Scheduled table run | < 5 minutes (existing `SCHEDULER_TABLE_RUN_TIMEOUT_SEC`) |
| Manual execute | Same as scheduler path |
| Metadata cache warm | Optional; disabled in validation (`DQ_CACHE_WARM_ON_STARTUP=false`) |

## Workflow execution (not benchmarked locally)

| Step | Expected |
|------|----------|
| Workflow tick HTTP round-trip | < 30s |
| Queue batch (20 messages) | < 2 minutes |

## Recommendations for live benchmark

After App deploy, run:

```bash
# Latency
for i in 1 2 3 4 5; do
  curl -w "%{time_total}\n" -o /dev/null -s https://<app>/api/workspace/config
done

# Rule execution (authenticated via browser session / OBO)
# Time one /api/execute/table call on a small table
```

Record results in workspace validation sign-off before Marketplace.
