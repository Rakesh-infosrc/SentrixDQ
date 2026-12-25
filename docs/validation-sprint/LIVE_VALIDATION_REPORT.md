# Live Validation Report — Production Validation Sprint

**Sprint date:** 2026-07-03  
**Mode:** Local production-profile (automated) + live workspace **pending**  
**Harness:** `backend/scripts/sprint_workspace_validation.py`  
**Artifacts:** `SPRINT_VALIDATION_RESULTS.json`, `SPRINT_BENCHMARK_RESULTS.json`, `evidence/`

---

## Executive summary

| Metric | Result |
|--------|--------|
| Automated checks (local) | **10 / 15 passed** |
| P0 failures | **0** |
| P0 blocked (requires live workspace) | **5** |
| Production code defects found | **0** |
| Validation harness fixes | **1** (deployment JSON parse in nested subprocess) |

**Live workspace validation has not been executed.** This report documents automated pre-flight results and the operator checklist required to complete live sign-off.

---

## Validation matrix

| # | Area | Status | Detail | Timing |
|---|------|--------|--------|--------|
| 1 | Databricks App deployment | **PASS** | Package 15/15; CLI v0.229+ required for `bundle deploy` | 12.1s |
| 2 | Workspace Identity | **PASS** | `WORKSPACE_IDENTITY_ENABLED=true` active | 0.04ms |
| 3 | OBO authentication | **BLOCKED** | Dev simulate user only; needs real `x-forwarded-access-token` | 39ms |
| 4 | SQL Warehouse binding | **BLOCKED** | `/ready` sql_warehouse skipped — bind `valueFrom: sql-warehouse` in App | 17ms |
| 5 | Unity Catalog browsing | **PASS** | `workspace-native` connection bound | 0.4ms |
| 6 | Delta metadata | **PASS** | Registry row present (local sim) | 0.5ms |
| 7 | Secret Scope access | **BLOCKED** | Run with `--credentials-file` in workspace | — |
| 8 | Rule execution | **BLOCKED** | Requires warehouse + table in workspace | — |
| 9 | Great Expectations execution | **BLOCKED** | Depends on rule execution | — |
| 10 | Scheduler workflow | **PASS** | Workflow mode + orchestrator script present | 0.3ms |
| 11 | Dashboard | **PASS** | `/api/dashboard/summary` → 200 | 77ms |
| 12 | Multi-user RBAC | **PASS** | Distinct JIT users (live scope enforcement pending) | 0.3ms |
| 13 | Restart recovery | **PASS** | Queue pull/ack primitives; live reclaim test pending | 0.1ms |
| 14 | Error handling | **PASS** | Scheduler tick without token → 401 | 172ms |
| 15 | Production logging | **PASS** | JSON structured logs (`timestamp`, `environment`, `service`) | 0.2ms |

---

## API timings (local production profile, 3-run avg)

| Endpoint | Avg (ms) | Max (ms) |
|----------|----------|----------|
| `/health` | 12.15 | 14.22 |
| `/ready` | 12.10 | 12.89 |
| `/api/workspace/config` | 14.09 | 16.52 |
| `/api/auth/me` | 10.18 | 10.96 |

---

## Failures

**None** in automated local sprint.

---

## Fixes applied during sprint

| Issue | Fix | Scope |
|-------|-----|-------|
| Sprint deployment check parsed polluted stdout when nested `--live` ran | Package-only `validate_deployment.py --json` in sprint harness | Validation harness only |

No business logic, API, or UI changes.

---

## Evidence collected

| Type | Location | Status |
|------|----------|--------|
| JSON results | `docs/validation-sprint/SPRINT_VALIDATION_RESULTS.json` | ✅ |
| Benchmarks | `docs/validation-sprint/SPRINT_BENCHMARK_RESULTS.json` | ✅ |
| Screenshots | `docs/validation-sprint/evidence/screenshots/` | ⏳ Operator |
| App runtime logs | `docs/validation-sprint/evidence/logs/` | ⏳ Operator |
| Workflow run logs | `docs/validation-sprint/evidence/logs/` | ⏳ Operator |

See `evidence/README.md` for screenshot naming and capture instructions.

---

## Live workspace completion checklist

```bash
# Prerequisites
# - Databricks CLI v0.229+ (current env: 0.18 — upgrade required)
# - Workspace profile configured (~/.databrickscfg)
# - SQL warehouse bound in app.yaml resources
# - SCHEDULER_SECRET_TOKEN on App + Workflow job

databricks bundle deploy -f deployment/databricks.yml -t dev

export SPRINT_VALIDATE_BASE_URL=https://<deployed-app-url>
python backend/scripts/sprint_workspace_validation.py \
  --live --base-url "$SPRINT_VALIDATE_BASE_URL" \
  --obo-token "$OBO_TOKEN" \
  --scheduler-token "$SCHEDULER_SECRET_TOKEN" \
  --write-reports

# Warehouse-backed checks (credentials file — do not commit)
python backend/scripts/sprint_workspace_validation.py \
  --credentials-file ./creds.json --write-reports
```

### Manual sign-off items

- [ ] App loads in workspace browser (screenshot `01-app-home.png`)
- [ ] `/api/auth/me` shows real workspace user, not `*.workspace.local`
- [ ] `/ready` shows `delta` and `sql_warehouse` status **ok**
- [ ] Catalog picker lists real UC catalogs
- [ ] Execute DQ on one table; GE results in Delta
- [ ] Run `data-sentinel-dq-orchestrator` job; queue processed
- [ ] Second user with restricted scope cannot access out-of-scope tables
- [ ] Restart App; verify queue READY messages reclaim
- [ ] Export App JSON logs from Databricks runtime

---

**Sprint status: INCOMPLETE — live workspace validation required.**
