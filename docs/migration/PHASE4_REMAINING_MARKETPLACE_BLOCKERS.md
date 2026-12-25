# Phase 4 — Remaining Marketplace Blockers

**Local validation:** 20/20 checks passed, 0 P0 code defects  
**Marketplace readiness:** ~82/100 (pending live workspace sign-off)

## P0 — Must resolve before Marketplace packaging

| # | Blocker | Owner action |
|---|---------|--------------|
| 1 | **Live workspace E2E** — OBO, UC browse, DQ run, workflow tick | Deploy App to target workspace and complete checklist in `PHASE4_PRODUCTION_VALIDATION_REPORT.md` |
| 2 | **SQL warehouse `valueFrom` binding** in deployed App manifest | Add `resources.sql_warehouse` + `DATABRICKS_HTTP_PATH` valueFrom |
| 3 | **`SCHEDULER_SECRET_TOKEN`** configured on App and Workflow job | Generate token; bind via secret scope |
| 4 | **Rule + GE execution** validated on real table | Run `/api/execute/table` in live workspace |
| 5 | **Workflow orchestrator** end-to-end | Run `data-sentinel-dq-orchestrator` job; verify queue processed |

## P1 — Required for listing quality

| # | Blocker |
|---|---------|
| 6 | Databricks CLI ≥ 0.229 — `bundle validate` in CI |
| 7 | Workflow job cluster profile validated (single-node template in `databricks.yml`) |
| 8 | Multi-user RBAC test with real workspace users (USER vs ADMIN) |
| 9 | Restart recovery test (App restart + queue message reclaim) |
| 10 | Marketplace assets — screenshots, docs, support contacts |

## P2 — Post-listing / Phase 5+

| Item |
|------|
| Anomaly scheduler migration to Workflows |
| Lineage nightly refresh via Workflow |
| Full cron evaluation in workflow tick |
| Performance SLA documentation from live benchmarks |

## Explicitly not blockers (by design)

- JSON bootstrap in local dev
- APScheduler in local dev
- GCP provider code paths (not shipped in Databricks App)
- Manual Integrations wizard (hidden in native mode)

---

**Do not begin Marketplace packaging until P0 items 1–5 are signed off in a live workspace.**
