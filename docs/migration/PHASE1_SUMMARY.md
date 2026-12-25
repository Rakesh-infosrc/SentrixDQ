# Phase 1 Summary — Platform Preparation & Databricks App Readiness

**Status:** Complete  
**Date:** 2026-07-03

## What changed

Phase 1 prepares Data Sentinel for Databricks App deployment without modifying rule engine, GE, API contracts, or dashboard business logic.

### 1. Databricks App packaging (`deployment/`)

| File | Purpose |
|------|---------|
| `deployment/app.yaml` | uvicorn command, production env vars, `PYTHONPATH` |
| `deployment/databricks.yml` | Asset bundle skeleton |
| `deployment/start.sh` | Local production-mode startup |
| `deployment/build.sh` | React build + staging |
| `deployment/requirements.txt` | Databricks-only deps |
| `deployment/env.production.example` | Production env template |
| `deployment/README.md` | Quick start |

### 2. Frontend packaging

- `backend/app/core/paths.py` — configurable `FRONTEND_DIST_PATH` with auto-detection
- `main.py` serves React from resolved path (local `frontend/dist` or `/app/frontend/dist`)
- `deployment/build.sh` automates `npm run build`

### 3. Runtime configuration

- Production defaults in `deployment/app.yaml`: `DATABRICKS_JSON_BOOTSTRAP=false`, no SQLite fallback, no local secrets
- `Settings.listen_port` reads `DATABRICKS_APP_PORT` for Apps runtime
- `FRONTEND_DIST_PATH` setting in `config.py`

### 4. Platform boundary validation

- `backend/scripts/check_platform_boundaries.py` — scans api/services for direct GCP SDK imports
- Refactored **mounted** routes:
  - `routes_catalog.py` → `catalog_stores` factory
  - `routes_ai.py` copilot feedback → `ai_feedback_store`
  - `catalog_scanner_service.py` → platform catalog stores
- Delta catalog stores: `providers/databricks/legacy/catalog_*_store.py`

### 5. Requirements cleanup

- `requirements-databricks.txt` — production Databricks deps (no `google-cloud-*`)
- `requirements-gcp.txt` — GCP extras for legacy `PLATFORM=gcp`
- `requirements.txt` → includes databricks only

### 6. Health & readiness

- `GET /ready` and `GET /api/ready` — Delta + SQL Warehouse checks when configured
- `app/services/platform/readiness.py`

### 7. Documentation

- `docs/migration/DEPLOYMENT_GUIDE.md`
- `docs/migration/LOCAL_DEVELOPMENT.md`

## Testing performed

```
pytest tests/test_platform_phase1.py
pytest tests/test_databricks_platform_provider.py
pytest tests/test_databricks_queue_reliability.py
pytest tests/test_metadata_cache.py tests/test_metadata_cache_service.py tests/test_control_plane_delta.py
python scripts/check_platform_boundaries.py
python -m compileall app
```

**Result:** 33 tests passed, boundary checker OK (5 grandfathered service files pending).

## Remaining risks

| Risk | Mitigation |
|------|------------|
| Databricks bundle not live-validated | Run `databricks bundle validate` in target workspace |
| Grandfathered GCP imports in unmounted routes | Phase 2 boundary strict mode |
| PAT onboarding still required | Phase 2 workspace identity |
| Catalog Delta stores need provisioned UC | Same as existing connection flow |
| `app.yaml` port substitution | Databricks replaces port at runtime; `listen_port` also reads `DATABRICKS_APP_PORT` |

## Next recommended phase

**Phase 2 — Workspace identity authentication**

- Remove PAT / manual host entry from Integrations
- Use Databricks App service principal + user forwarding
- Map workspace users to existing RBAC
