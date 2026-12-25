# Rollback Guide — DQ Spark Execution

Use this guide to revert to SQL-only execution without redeploying code.

## Immediate kill switch (no restart if using env reload)

```env
DQ_SPARK_EXECUTION_ENABLED=false
```

Effect:

- All rules run on SQL Warehouse
- Spark sessions are not created
- Existing cached sessions remain until TTL or restart

**Recommended:** restart backend after change to clear Connect sessions.

## Soft rollback (keep Spark available, disable auto-routing)

```env
DQ_SPARK_EXECUTION_ENABLED=true
DQ_SPARK_AUTO_ROUTING_ENABLED=true
DQ_SPARK_AUTO_ROUTING_MIN_RULES=9999
```

Effectively forces SQL for all tables (threshold unreachable) while keeping infrastructure in place for testing.

## Per-table / per-rule rollback

No config change required. Set rule metadata:

```json
{ "meta": { "execution_route": "sql" } }
```

Persists in table config; overrides Spark for that rule only.

## Disable fallback (fail fast on Spark errors)

Only if you need to surface Spark failures instead of silent SQL retry:

```env
DQ_SPARK_FALLBACK_SQL=false
```

**Warning:** failed Spark rules return ERROR; use only during debugging.

## Clear session cache

```bash
# Restart backend process (preferred)
# Or call invalidate via ops script / Python shell:
from app.services.databricks.connect_session import reset_connect_session_manager
reset_connect_session_manager()
```

## Rollback validation checklist

- [ ] `GET /api/health/spark` shows `dq_spark_execution_enabled: false` (or high threshold)
- [ ] Table run `[DQ_METRICS]` shows `execution_route: sql`
- [ ] No new `spark_fallback_count` increments
- [ ] Scheduler runs complete within prior SQL latency baseline
- [ ] Rule results unchanged vs pre-Spark baseline

## Re-enable after rollback

1. Restore production env from `docs/production/CONFIGURATION.md`
2. Canary one table (≥ 5 rules)
3. Monitor `spark_fallback_count` for 24h before broad rollout
