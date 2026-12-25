# Troubleshooting Guide — DQ Spark Execution

## All rules run on SQL unexpectedly

| Check | Fix |
|-------|-----|
| `DQ_SPARK_EXECUTION_ENABLED=false` | Set to `true` and restart |
| Rule count &lt; `DQ_SPARK_AUTO_ROUTING_MIN_RULES` | Expected; lower threshold or add rules |
| `table_routing_reason: below_rule_threshold` in metrics | Same as above |
| Expectation not in allowlist | Add to `DQ_SPARK_RULE_ALLOWLIST` |
| `spark_compute_unavailable` | Add `cluster_id` or enable serverless on connection |
| Non-Databricks datasource | Spark only supports Databricks |

## Spark rule ERROR with SQL fallback

Symptoms: `execution_route: spark_fallback_sql` in rule details.

1. Check `details.spark_error` on the rule result.
2. Verify cluster is running (classic) or serverless quota available.
3. Confirm `databricks-connect` version matches runtime.
4. Hit `/api/health/spark` — `databricks_connect_installed` must be true.
5. If transient, increase `DQ_SPARK_SESSION_RETRIES`.

## High `spark_session_ms` on every run

- First run per connection pays Connect cold-start (~5–15s typical).
- Subsequent runs on same connection should reuse session (`cached_session_count ≥ 1`).
- If session never reuses: check TTL eviction (`DQ_SPARK_SESSION_TTL_SECONDS`) or invalidation after errors.

## Session leak suspicion

1. Scrape `/api/health/spark` periodically.
2. `cached_session_count` should ≤ number of active Databricks connections in use.
3. Health endpoint calls `cleanup_expired()` on each request.
4. Restart backend to `close_all()` if count is stuck high.

## Concurrent table runs

- Session manager is thread-safe; one Spark session per `connection_id`.
- Multiple tables on the **same** connection share a session (by design).
- If runs interfere, verify rules target different tables and partition filters are correct.

## Connect import error

```
databricks-connect is not installed
```

Install matching package in backend environment:

```bash
pip install databricks-connect==<runtime-matched-version>
```

## Mixed `execution_route` on large tables

Expected when a table mixes:

- Allowlisted expectations (Spark) and
- SQL-only rules (`QueryExpectations`, statistical, custom SQL)

Review per-rule `execution_route` in results.

## Parity mismatch (Spark vs SQL)

1. Do **not** expand allowlist until root-caused.
2. Set `rule.meta.execution_route: sql` on affected rule.
3. File issue with expectation name, table, and sample kwargs.
4. Reference parity reports: `docs/DQ_PHASE2*_PARITY_REPORT.md`.
