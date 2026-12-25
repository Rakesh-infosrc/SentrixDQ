# Phase 3 — Databricks Native Platform Summary

Phase 3 makes Unity Catalog Delta the single source of truth for production, migrates scheduling to Databricks Workflows, completes Secret Scope / workspace-identity credential paths, and replaces connection-centric scope UX with Catalog → Schema → Table navigation in workspace-native mode.

**Rule engine, GE, business logic, API contracts, and dashboard functionality were not modified.**

---

## Files Modified

### Backend (new)
| File | Purpose |
|------|---------|
| `backend/app/services/platform/native_mode.py` | Production vs dev platform flags |
| `backend/app/services/databricks/workflow_scheduler.py` | Workflow tick, queue consumer, due schedules |
| `backend/scripts/validate_native_runtime.py` | Native deployment validation harness |
| `backend/tests/test_platform_phase3.py` | Phase 3 unit tests |
| `deployment/workflows/dq_orchestrator.py` | Databricks Job task calling App tick endpoint |

### Backend (updated)
| File | Change |
|------|--------|
| `backend/app/providers/databricks/control_plane_store.py` | Delta-only connection registry; platform catalog reads/writes |
| `backend/app/providers/databricks/sql_client.py` | Default credentials from workspace identity |
| `backend/app/providers/databricks/secrets_adapter.py` | Skip local encrypted files when `USE_LOCAL_SECRETS=false` |
| `backend/app/providers/databricks/workflow_adapter.py` | SP token for Jobs API |
| `backend/app/services/scheduler/table_scheduler.py` | APScheduler gated to local dev only |
| `backend/app/api/routes_scheduler.py` | Workflow trigger allowed in prod; `/workflows/tick` endpoint |
| `backend/app/services/databricks/workspace_connection_service.py` | Persist workspace connection to Delta |
| `backend/app/core/databricks_config.py` | `DATABRICKS_DQ_WORKFLOW_JOB_ID` |
| `backend/app/main.py` | Startup messaging for workflow scheduler |

### Frontend (platform UX only)
| File | Change |
|------|--------|
| `frontend/src/components/app/CatalogScopePicker.tsx` | Catalog → Schema → Table picker |
| `frontend/src/components/app/AppHeader.tsx` | Native mode uses UC picker instead of connection popover |

### Deployment
| File | Change |
|------|--------|
| `deployment/databricks.yml` | `data-sentinel-dq-orchestrator` job resource |
| `deployment/app.yaml` | Workflow name + frontend path |

### Documentation
| File | Purpose |
|------|---------|
| `docs/migration/PHASE3_SUMMARY.md` | This file |
| `docs/migration/PHASE3_DELTA_MIGRATION.md` | Delta migration report |
| `docs/migration/PHASE3_SCHEDULER_MIGRATION.md` | Scheduler migration report |
| `docs/migration/PHASE3_SECRET_MIGRATION.md` | Secret migration report |
| `docs/migration/PHASE3_NATIVE_VALIDATION.md` | Runtime validation report |
| `docs/migration/PHASE3_REMAINING_NON_NATIVE.md` | Remaining non-native components |

---

## Architecture Changes

```mermaid
flowchart TB
    subgraph prod [Production Databricks App]
        WI[Workspace Identity OBO/SP]
        Delta[(UC Delta control plane)]
        Queue[scheduler.queue]
        App[FastAPI App]
        WI --> App
        App --> Delta
        App --> Queue
    end
    subgraph workflow [Databricks Workflow Job]
        Tick[dq_orchestrator.py]
        Tick -->|POST /api/scheduler/workflows/tick| App
    end
    subgraph dev [Local Development]
        APS[APScheduler in-process]
        JSON[Optional JSON bootstrap]
        APS --> App
        JSON -.-> App
    end
```

| Layer | Before Phase 3 | After Phase 3 |
|-------|----------------|---------------|
| Connection registry | Always `databricks_connections.json` | Delta `dq_bootstrap.control.connections` in prod |
| Credentials | Encrypted local file + Secret Scope | OBO/SP only in prod; local file dev-only |
| Scheduler | APScheduler (disabled in prod, no replacement wired) | Databricks Workflow + Delta queue + HTTP tick |
| SQL client defaults | Env PAT / per-connection PAT | Workspace identity auto-resolution |
| Header UX | Multi-connection picker | UC Catalog/Schema/Table in native mode |

---

## Delta Migration Report

See [PHASE3_DELTA_MIGRATION.md](./PHASE3_DELTA_MIGRATION.md).

**Summary:** `DATABRICKS_JSON_BOOTSTRAP=false` now disables JSON writes for connections and credentials. `list_connections_delta()` reads from `{DATABRICKS_DQ_CATALOG}.control.connections`. `registry_put_connection()` writes Delta only in production mode.

---

## Scheduler Migration Report

See [PHASE3_SCHEDULER_MIGRATION.md](./PHASE3_SCHEDULER_MIGRATION.md).

**Summary:** APScheduler runs only when `use_apscheduler()` is true (local dev). Production uses `data-sentinel-dq-orchestrator` Workflow job → `deployment/workflows/dq_orchestrator.py` → `POST /api/scheduler/workflows/tick` → enqueue due schedules + process `scheduler.queue`.

---

## Secret Migration Report

See [PHASE3_SECRET_MIGRATION.md](./PHASE3_SECRET_MIGRATION.md).

**Summary:** `bootstrap_save_credentials` / `bootstrap_load_credentials` no-op when `USE_LOCAL_SECRETS=false`. `DatabricksSecretsAdapter` skips encrypted file writes in production. SQL access uses workspace OBO or App SP.

---

## Native Runtime Validation Report

See [PHASE3_NATIVE_VALIDATION.md](./PHASE3_NATIVE_VALIDATION.md).

**Run:**
```bash
cd backend
python scripts/validate_native_runtime.py
python scripts/validate_native_runtime.py --live --base-url https://<app-url>
```

**SQL Warehouse binding:** Set `DATABRICKS_HTTP_PATH` via App `app.yaml` `valueFrom: sql-warehouse` (documented in validation report). Phase 3 validator checks `workspace_host` + `http_path` presence when workspace identity is active.

**Real Apps deployment:** Live validation requires deployed App with user authorization enabled; dev simulation (`WORKSPACE_IDENTITY_DEV_SIMULATE`) is not sufficient for marketplace sign-off.

---

## Testing Evidence

```bash
cd backend
pytest tests/test_platform_phase3.py tests/test_workspace_identity.py -q
python scripts/validate_native_runtime.py
```

---

## Remaining Marketplace Blockers

See [PHASE3_REMAINING_NON_NATIVE.md](./PHASE3_REMAINING_NON_NATIVE.md).

| Blocker | Priority |
|---------|----------|
| Live E2E in workspace (OBO + UC + Workflow tick) | P0 |
| `SCHEDULER_SECRET_TOKEN` + `DATABRICKS_HTTP_PATH` bound in App manifest | P0 |
| Workflow job cluster profile validated per workspace | P1 |
| Marketplace listing assets | P1 |
| CI bundle deploy + smoke test | P1 |

**Estimated marketplace readiness: ~78/100** (up from ~68 post–Phase 2).

---

**Marketplace packaging not started.** Awaiting approval before Phase 4 (Marketplace).
