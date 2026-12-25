# Production Deployment Guide — DQ Spark Execution

## Prerequisites

1. **Databricks workspace** with SQL Warehouse (existing) and Spark compute:
   - Cluster ID for classic Connect, or serverless Connect (host + PAT).
2. **Backend package**: `databricks-connect` version matched to your Databricks Runtime.
3. **Connection registry** entries include `server_hostname`, `access_token`, and `cluster_id` (or serverless).
4. **Benchmark validation** completed on a representative table (see `docs/DQ_SPARK_MIGRATION_READINESS_REPORT.md`).

## Deployment steps

### 1. Stage configuration (non-production)

```env
DQ_SPARK_EXECUTION_ENABLED=true
DQ_SPARK_AUTO_ROUTING_ENABLED=true
DQ_SPARK_AUTO_ROUTING_MIN_RULES=5
DQ_SPARK_FALLBACK_SQL=true
DQ_SPARK_RULE_ALLOWLIST=<27-expectation list from .env.example>
```

### 2. Deploy backend

- Deploy the DQ backend with the Spark-enabled build.
- Ensure `databricks-connect` is in the runtime image / virtualenv.
- No frontend changes are required for Spark routing.

### 3. Verify health

```bash
curl -s http://<host>/api/health/spark | jq
```

Confirm:

- `dq_spark_execution_enabled: true`
- `databricks_connect_installed: true`
- `cached_session_count` is 0 before first run (expected)

### 4. Canary table run

Pick a Databricks table with **≥ 5 rules** from the allowlist:

1. Run a full table execution via API or scheduler.
2. Inspect `[DQ_METRICS]` log line: `execution_route` should be `spark` or `mixed`.
3. Confirm rule results match prior SQL baseline (parity reports in `docs/DQ_PHASE2*_PARITY_REPORT.md`).

### 5. Production rollout

| Phase | Scope | Gate |
|-------|-------|------|
| Canary | 1–3 tables, ≥5 rules | Parity + metrics review |
| Limited | 10–20% of scheduled tables | No elevated ERROR rate |
| Full | All eligible Databricks tables | SLO stable 48h |

## What stays on SQL permanently

- `QueryExpectations` and custom SQL rules
- Statistical expectations (KL, z-score, median, mean, stdev, distribution)
- Tables with **&lt; 5 rules** when auto-routing is enabled (default)
- Non-Databricks datasources

## Architecture (table run)

```
run_table_checks
  ├─ resolve_table_spark_routing (threshold + datasource policy)
  ├─ SQL batch prepare (always — metadata, casing, fallback)
  ├─ SparkRunContext (lazy, only when policy active)
  └─ per-rule: resolve_execution_route → Spark or SQL (+ fallback)
```
