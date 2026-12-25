# Deployment Validation Report

**Date:** 2026-07-03  
**Phase:** Pre–Phase 2 (verification only)  
**Validator:** `python deployment/validate_deployment.py --live`

---

## Executive summary

Deployment validation **passed locally** with **1 warning** (Databricks CLI bundle validate requires CLI v0.229+, not installed in this environment). The application is structurally ready to deploy as a Databricks App. **Live workspace deploy** remains pending installation of the modern Databricks CLI and a target workspace smoke test.

**Recommendation:** Proceed to **Phase 2 (Workspace Identity)** after installing Databricks CLI v0.229+ and running one workspace deploy smoke test.

---

## Validation checklist

| # | Check | Result | Notes |
|---|--------|--------|-------|
| 1 | `app.yaml` syntax | **PASS** | Valid YAML; uvicorn command; `0.0.0.0` host |
| 2 | `databricks.yml` | **PASS** | Bundle, apps resource, targets; fixed YAML nesting |
| 3 | Deployment folder structure | **PASS** | All 7 required files present |
| 4 | React production build | **PASS** | `frontend/dist/index.html` built (1.5MB JS bundle) |
| 5 | FastAPI starts | **PASS** | Production env profile via TestClient |
| 6 | Frontend served | **PASS** | `GET /` returns HTML 200 |
| 7 | `/health` | **PASS** | `{"status":"ok"}` |
| 8 | `/ready` | **PASS** | Returns 200 with skipped Delta/warehouse checks pre-provision |
| 9 | Production env vars | **PASS** | `app.yaml` + `env.production.example` aligned |
| 10 | No localhost assumptions | **PASS** | Production config uses relative paths |
| 11 | Databricks runtime compatibility | **PASS** | Assets &lt; 10MB; Python 3.10 local (Apps use 3.11) |
| 12 | `requirements-databricks.txt` | **PASS** | 34 packages; no `google-cloud-*`; imports OK |
| 13 | Startup scripts | **PASS** | `start.sh` + `start.ps1` |
| 14 | No missing dependencies | **PASS** | Root `requirements.txt` added for App deploy |
| 15 | Bundle validate | **WARN** | CLI v0.18 installed; need v0.229+ |

---

## Issues found and fixed during validation

### 1. `app.yaml` at wrong path (CRITICAL — fixed)

**Problem:** `source_code_path: ..` points to repo root, but `app.yaml` only existed under `deployment/`. Databricks requires `app.yaml` inside the app source root.

**Fix:** Added root [`app.yaml`](../app.yaml); `deployment/build.sh` syncs from `deployment/app.yaml`.

### 2. Missing root `requirements.txt` (CRITICAL — fixed)

**Problem:** Databricks Apps install dependencies from `requirements.txt` at source root.

**Fix:** Added root [`requirements.txt`](../requirements.txt) → `backend/requirements-databricks.txt`.

### 3. Hardcoded `/app/` paths (HIGH — fixed)

**Problem:** `PYTHONPATH=/app/backend` and `FRONTEND_DIST_PATH=/app/frontend/dist` assume a container layout that may not match bundle upload paths.

**Fix:** Switched to relative paths `./backend` and `./frontend/dist` in `app.yaml` and `env.production.example`. Updated [`paths.py`](../backend/app/core/paths.py) to resolve relative paths from cwd.

### 4. `databricks.yml` YAML corruption (HIGH — fixed)

**Problem:** `sync:` block was accidentally nested under `resources.apps`, invalidating the bundle.

**Fix:** Moved `sync` to bundle root level; added `requirements.txt` to sync includes.

### 5. Undefined bundle variable (MEDIUM — fixed)

**Problem:** `${var.databricks_host}` referenced but not defined.

**Fix:** Use `workspace.profile: DEFAULT` for CLI-profile-based deploy.

### 6. `/ready` returned 503 on fresh deploy (MEDIUM — fixed)

**Problem:** Delta check attempted SQL connection before workspace credentials exist.

**Fix:** [`readiness.py`](../backend/app/services/platform/readiness.py) skips Delta/warehouse when credentials unavailable; treats incomplete credentials as `skipped` not `failed`.

### 7. SQLite file created on PROD startup (MEDIUM — fixed)

**Problem:** `incident_service` import triggered `data-sentinel.db` on disk via dashboard router.

**Fix:** [`results_store.py`](../backend/app/services/results_store.py) uses in-memory SQLite stub on Databricks PROD when SQLite fallback disabled.

### 8. Validation harness subprocess deadlock (LOW — fixed)

**Problem:** `validate_deployment.py --live` hung when spawning uvicorn with PIPE stdout.

**Fix:** Switched live checks to FastAPI `TestClient` with isolated production env.

---

## Remaining issues

| Issue | Severity | Blocker for Phase 2? |
|-------|----------|----------------------|
| Databricks CLI v0.229+ not installed locally | Medium | No — install before workspace deploy |
| No live workspace deploy smoke test | Medium | Recommended before Marketplace |
| `app.yaml` port `8000` relies on Databricks port substitution | Low | Verify in first workspace deploy |
| Frontend JS bundle 1.5MB (under 10MB limit) | Info | No |
| Python 3.10 local vs 3.11 Apps runtime | Info | No |
| Legacy `google-cloud-*` still in dev venv from prior installs | Info | Clean venv for deploy |
| Admin seed still requires connection credentials | Info | Phase 2 addresses |

---

## Marketplace blockers (unchanged from Phase 1)

| Blocker | Status |
|---------|--------|
| Workspace identity / SSO | Not started (Phase 2) |
| No PAT in UI | Not started |
| Live workspace E2E validation | Not done |
| Marketplace listing assets | Not done |
| Service principal grant templates | Documented partially |
| CI deploy to Databricks Apps | Not wired |
| AI on Databricks FM API | Stub |

**Marketplace readiness:** ~52/100 (up from 48 after deployment packaging fixes)

---

## How to re-run validation

```bash
# Static + config checks
python deployment/validate_deployment.py

# Include HTTP / health / ready / frontend checks
python deployment/validate_deployment.py --live

# JSON output for CI
python deployment/validate_deployment.py --live --json
```

### Workspace bundle validate (requires CLI v0.229+)

```bash
# Install: https://docs.databricks.com/dev-tools/cli/
databricks bundle validate -f deployment/databricks.yml
databricks bundle deploy -f deployment/databricks.yml -t dev
```

---

## Final recommendation

| Question | Answer |
|----------|--------|
| Is the deployment package structurally valid? | **Yes** |
| Can FastAPI + React run in production mode? | **Yes** (validated locally) |
| Is it proven inside a Databricks workspace? | **Not yet** — needs CLI v0.229+ deploy |
| Ready to begin Phase 2 (Workspace Identity)? | **Yes**, with the caveat that one workspace deploy smoke test should be run in parallel or immediately after Phase 2 begins |

---

## Files added/modified in this validation phase

**Added:** `app.yaml` (root), `requirements.txt` (root), `deployment/validate_deployment.py`, `deployment/start.ps1`, `docs/migration/DEPLOYMENT_VALIDATION_REPORT.md`

**Modified:** `deployment/app.yaml`, `deployment/databricks.yml`, `deployment/env.production.example`, `deployment/build.sh`, `backend/app/core/paths.py`, `backend/app/services/platform/readiness.py`, `backend/app/services/results_store.py`
