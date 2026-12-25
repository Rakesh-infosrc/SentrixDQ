# Monitoring Guide — DQ Spark Execution

## Health endpoint

`GET /api/health/spark`

```json
{
  "status": "ok",
  "dq_spark_execution_enabled": true,
  "dq_spark_auto_routing_enabled": true,
  "dq_spark_auto_routing_min_rules": 5,
  "dq_spark_fallback_sql": true,
  "dq_spark_session_ttl_seconds": 900,
  "dq_spark_session_retries": 2,
  "allowlist_size": 27,
  "databricks_connect_installed": true,
  "cached_session_count": 1,
  "cached_sessions": {
    "conn-uuid": { "age_seconds": 120.5, "idle_seconds": 45.2 }
  }
}
```

### Alerts to configure

| Signal | Threshold | Action |
|--------|-----------|--------|
| `cached_session_count` grows unbounded | > 2× connection count for 1h | Investigate session leak |
| `databricks_connect_installed: false` | any | Fix deployment image |
| `spark_fallback_count` spike | > 10% of rules | Check Connect / cluster health |
| Table run `execution_route: sql` for large tables | sustained after rollout | Verify threshold + allowlist |

## Structured execution metrics

Each table run logs a `[DQ_METRICS]` JSON line when `DQ_EXEC_METRICS_ENABLED=true`.

### Spark-specific fields

| Field | Type | Meaning |
|-------|------|---------|
| `execution_route` | `sql` \| `spark` \| `mixed` | Aggregate route for the run |
| `spark_session_ms` | float | Connect session acquisition (first Spark rule) |
| `dataframe_load_ms` | float | Table DataFrame load time |
| `spark_rule_execution_ms` | float | Sum of Spark rule durations |
| `sql_rule_execution_ms` | float | Sum of SQL + fallback rule durations |
| `spark_fallback_count` | int | Rules that failed Spark and ran on SQL |
| `total_rule_count` | int | Rules in the run |
| `table_routing_reason` | string | Why table policy chose SQL or Spark |

### Example log query (grep / Loki / CloudWatch)

```
[DQ_METRICS] {"execution_route":"spark","spark_session_ms":8421.2,"dataframe_load_ms":2103.5,...}
```

### Dashboards

Suggested panels:

1. **P50/P95 `spark_session_ms`** — cold start cost
2. **`execution_route` distribution** — spark vs sql vs mixed
3. **`spark_fallback_count` rate** — degradation indicator
4. **`rules_ms` vs `spark_rule_execution_ms + sql_rule_execution_ms`** — overhead check
5. **`cached_session_count`** from health scrapes

## Per-rule details

Rule results include `details.execution_route`:

- `sql` — SQL Warehouse
- `spark` — Spark / GE
- `spark_fallback_sql` — Spark error, SQL retry succeeded

Use drilldown / history APIs to inspect individual rule routes.
