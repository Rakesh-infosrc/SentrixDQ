# Marketplace Readiness Report — Production Validation Sprint

**Assessment date:** 2026-07-03  
**Readiness score:** **62 / 100** (live workspace not validated)  
**Marketplace packaging:** **Not started** (per directive)

---

## Score breakdown

| Category | Weight | Score | Notes |
|----------|--------|-------|-------|
| Deployment package | 15% | 14/15 | All files valid; bundle CLI blocked |
| Workspace identity & OBO | 15% | 8/15 | Code ready; live OBO unverified |
| Data plane (UC, Delta, warehouse) | 20% | 10/20 | Local sim only |
| DQ execution (rules + GE) | 15% | 0/15 | Not run in workspace |
| Scheduler & workflows | 10% | 8/10 | Config + script; E2E pending |
| Security & RBAC | 10% | 7/10 | PAT blocked, scheduler 401; live RBAC pending |
| Observability | 5% | 5/5 | JSON logging configured |
| Listing assets & CI | 10% | 0/10 | Not started |

---

## P0 gates for Marketplace submission

| Gate | Status |
|------|--------|
| Deploy App to target workspace | ❌ Blocked — Databricks CLI v0.229+ required |
| Real OBO authentication | ❌ Not validated |
| SQL warehouse bound in deployed App | ❌ Not validated |
| Delta control plane live queries | ❌ Not validated |
| Secret Scope read/write | ❌ Not validated |
| Rule + GE execution on real table | ❌ Not validated |
| Workflow orchestrator E2E | ❌ Not validated |
| Multi-user RBAC in workspace | ❌ Not validated |
| Restart recovery in App runtime | ❌ Not validated |
| Marketplace listing assets | ❌ Not started |

---

## What is ready

- Production env profile (`app.yaml`): Delta-only, no local secrets, workflow scheduler, workspace identity
- Deployment package validates 15/15 structural checks
- Health (`/health`) and readiness (`/ready`) endpoints operational
- Dashboard API responds in production profile
- Scheduler endpoints reject unauthenticated requests (401)
- JSON structured logging for Databricks App log ingestion
- Workflow job definition in `deployment/databricks.yml`
- Sprint harness for repeatable live validation

---

## Operator prerequisites (before live sprint)

1. **Upgrade Databricks CLI** to v0.229+ ([install guide](https://docs.databricks.com/dev-tools/cli/install.html))
2. Configure workspace profile: `databricks auth login`
3. Bind SQL warehouse in `app.yaml`:

```yaml
resources:
  - name: sql-warehouse
    sql_warehouse:
      id: <warehouse-id>
env:
  - name: DATABRICKS_HTTP_PATH
    valueFrom: sql-warehouse
```

4. Set `SCHEDULER_SECRET_TOKEN` on App and Workflow job (prefer secret scope reference)
5. Provision `dq_bootstrap` catalog with required schemas
6. Enable App user authorization

---

## Remaining work (ordered)

| Priority | Item | Owner |
|----------|------|-------|
| P0 | Upgrade CLI + `bundle deploy` | Operator |
| P0 | Complete live sprint checklist | Operator + QA |
| P0 | Rule/GE smoke on sample table | Operator |
| P0 | Workflow tick E2E | Operator |
| P1 | Multi-user RBAC screenshots | QA |
| P1 | Performance benchmarks in workspace | QA |
| P2 | Marketplace screenshots, docs, support contacts | Product |
| P2 | CI bundle validate in pipeline | Engineering |

---

## Comparison to Phase 4 local validation

Phase 4 local harness: **20/20 passed**, 0 P0 failures.  
Sprint adds **live-only** gates (OBO, warehouse, secrets, rule/GE execution) that cannot pass without workspace deploy.

**Marketplace packaging must not begin until all P0 gates above are green.**
