# Configuration Guide — DQ Spark Execution

## Core flags

| Variable | Default | Description |
|----------|---------|-------------|
| `DQ_SPARK_EXECUTION_ENABLED` | `false` | Global kill switch for Spark / Connect |
| `DQ_SPARK_FALLBACK_SQL` | `true` | Retry failed Spark rules on SQL Warehouse |
| `DQ_SPARK_CACHE_DF` | `false` | Cache DataFrame after table load |
| `DQ_SPARK_RULE_ALLOWLIST` | `""` | Comma-separated expectation IDs routed to Spark |

## Automatic routing (production)

| Variable | Default | Description |
|----------|---------|-------------|
| `DQ_SPARK_AUTO_ROUTING_ENABLED` | `true` | Apply rule-count threshold policy |
| `DQ_SPARK_AUTO_ROUTING_MIN_RULES` | `5` | Minimum rules to activate Spark for a table run |

### Default policy

When **all** of the following are true, eligible rules run on Spark:

1. Datasource is **Databricks**
2. `DQ_SPARK_EXECUTION_ENABLED=true`
3. Connection has Spark compute config
4. Table run has **≥ `DQ_SPARK_AUTO_ROUTING_MIN_RULES`** rules
5. Expectation is in allowlist **and** migrated set (27 expectations)

Otherwise **all rules** run on SQL for that table.

### Per-rule override

Set on individual rules via metadata:

```json
{ "meta": { "execution_route": "sql" } }
```

or `"spark"` to force Spark when policy and compute allow it.

### Disable threshold (testing)

```env
DQ_SPARK_AUTO_ROUTING_ENABLED=false
```

Spark routing applies per-rule without the rule-count gate (useful for single-rule validation).

## Session management

| Variable | Default | Description |
|----------|---------|-------------|
| `DQ_SPARK_SESSION_TTL_SECONDS` | `900` | Evict idle Connect sessions after 15 min |
| `DQ_SPARK_SESSION_RETRIES` | `2` | Retry attempts on transient Connect failures |

Sessions are cached **per connection_id** and shared across concurrent table runs.

## Metrics

| Variable | Default | Description |
|----------|---------|-------------|
| `DQ_EXEC_METRICS_ENABLED` | `true` | Emit `[DQ_METRICS]` JSON after each table run |

## Recommended production profile

```env
DQ_SPARK_EXECUTION_ENABLED=true
DQ_SPARK_AUTO_ROUTING_ENABLED=true
DQ_SPARK_AUTO_ROUTING_MIN_RULES=5
DQ_SPARK_FALLBACK_SQL=true
DQ_SPARK_SESSION_TTL_SECONDS=900
DQ_SPARK_SESSION_RETRIES=2
DQ_EXEC_METRICS_ENABLED=true
```

Copy the full allowlist from `backend/.env.example`.
