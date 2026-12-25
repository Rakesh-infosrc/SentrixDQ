# DQ Warehouse Operations Review (Phase 4)

**Date:** 2026-06-24

## Workspace evaluation checklist

| Area | Recommendation | Status |
|------|----------------|--------|
| Warehouse sizing | Use serverless or right-sized PRO warehouse for metadata CRUD bursts | Review per workspace |
| Serverless SQL | Lower cold-start for sporadic CRUD; evaluate cost vs always-on | Deferred to ops |
| Photon | Enable on warehouse used by backend SQL client | Recommended |
| Query plans | EXPLAIN MERGE on `config.rules`, `results.rule_results` | Run after deploy |
| Delta OPTIMIZE | Schedule on `results.rule_results`, `results.execution_events` | Weekly |
| ZORDER | `(connection_id, execution_id)` on high-write results tables | Recommended |
| VACUUM | 7-day retention default; align with compliance | Document per env |
| Small files | Monitor after bulk persist; OPTIMIZE if file count > 1000/table | Monitor |
| Prepared statements | Connector uses parameterized MERGE; template stable | OK |

## Applied code optimizations

- MERGE INTO for control plane (Phase 1) and results layer (Phase 4)
- Connection pooling in `DatabricksSqlClient`
- Bulk persist at end of run (existing Phase 1 persistence redesign)

## Deferred

- Automated OPTIMIZE job (ops-owned)
- Per-connection warehouse routing
