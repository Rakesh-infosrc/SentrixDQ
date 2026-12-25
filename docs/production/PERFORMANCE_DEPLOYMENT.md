# Performance Deployment Runbook

## Rollout order

1. **Phase 0** — Deploy telemetry; verify `[DQ_METRICS]` shows non-zero `persist_ms` on sync runs
2. **Phase 1** — `DQ_SQL_POOL_ENABLED=true`, `DQ_SQL_MERGE_ENABLED=true`
3. **Phase 2** — `DQ_METADATA_CACHE_ENABLED=true`, `DQ_PARTIAL_RULE_SYNC=true`
4. **Phase 3** — `DQ_PERSIST_ASYNC=true`
5. **Phase 4** — Results MERGE (same `DQ_SQL_MERGE_ENABLED`)
6. **Phase 5** — Only if Decision Gate fails: `DQ_SPARK_RESULT_PERSIST_ENABLED=true`

## Validation after each phase

```bash
python backend/scripts/production_validation.py  # table execution
python backend/scripts/benchmark_persistence_crud.py --connection-id <id>
python backend/scripts/update_performance_dashboard.py --phase N --input docs/benchmarks/phaseN_<date>.json
```

## Defaults (`.env.example`)

All optimization flags default **enabled** except `DQ_SPARK_RESULT_PERSIST_ENABLED=false`.

## Monitoring

- `[DQ_METRICS]` — per-run timings and warehouse counters
- `[DQ_PERSIST_ASYNC]` — background persist attempts
- `docs/DQ_PERFORMANCE_DASHBOARD.md` — phase comparison table
