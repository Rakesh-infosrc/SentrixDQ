# Operational Runbook — DQ Spark Execution

## Daily checks

| Check | Command / source | Expected |
|-------|------------------|----------|
| API health | `GET /api/health` | `status: ok` |
| Spark readiness | `GET /api/health/spark` | Connect installed, flags correct |
| Session cache | `cached_session_count` in health | ≤ active connections |
| Failed runs | History / alerts | No spike in ERROR or fallback |

## Scheduled job review (weekly)

1. Sample 5 table runs with `execution_route: spark` — confirm scores stable.
2. Review P95 `spark_session_ms` — should not climb week-over-week.
3. Confirm `spark_fallback_count / total_rule_count` &lt; 1%.
4. Verify no new statistical expectations added to allowlist (out of scope).

## Incident: Spark cluster unavailable

**Severity:** Medium (SQL fallback active if `DQ_SPARK_FALLBACK_SQL=true`)

1. Confirm fallback is working (`spark_fallback_count` increasing, runs still PASS/FAIL correctly).
2. Fix Databricks cluster / serverless quota.
3. Optional: set `DQ_SPARK_EXECUTION_ENABLED=false` if fallback latency unacceptable.
4. After recovery, invalidate sessions: restart backend or wait for TTL.

## Incident: elevated ERROR rate on Spark rules

1. Identify affected `expectation` from rule results.
2. Check `spark_error` in rule details.
3. If single expectation: set `execution_route: sql` on rule.
4. If widespread: disable Spark (`DQ_SPARK_EXECUTION_ENABLED=false`).
5. Post-mortem: parity test on failing expectation.

## Incident: backend memory growth

1. Check `cached_session_count` via health endpoint.
2. Run health endpoint (triggers `cleanup_expired`).
3. Restart backend if sessions stuck.
4. Review concurrent table run volume per connection.

## Deployment change procedure

1. Update env per `CONFIGURATION.md`
2. Deploy backend
3. `curl /api/health/spark`
4. Canary table execution
5. Monitor `[DQ_METRICS]` for 1 hour
6. Proceed to full traffic or rollback per `ROLLBACK.md`

## On-call quick reference

| Symptom | First action |
|---------|--------------|
| Slow table runs | Check `execution_route`; if `sql` + high rule count, verify Spark enabled |
| All SQL, was Spark | Check rule count vs threshold |
| Spark ERROR | Fallback should recover; if not, kill switch |
| Connect errors | Retry config + cluster status |
| Parity dispute | Force SQL on rule; open engineering ticket |

## Contacts / references

- Migration readiness: `docs/DQ_SPARK_MIGRATION_READINESS_REPORT.md`
- Benchmark break-even: ~5 rules (`DQ_SPARK_AUTO_ROUTING_MIN_RULES`)
- Parity evidence: `docs/DQ_PHASE2E_PARITY_REPORT.md`
- Config template: `backend/.env.example`
