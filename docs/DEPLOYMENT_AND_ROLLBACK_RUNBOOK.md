# SentrixDQ — Deployment & Rollback Runbook

This runbook documents the verified procedure for building, validating, deploying, monitoring, and rolling back **SentrixDQ** on **Databricks Apps** (`--profile Personal`).

---

## 1. Protected Infrastructure (Do Not Recreate)

| Component | Target | Safeguard |
|---|---|---|
| Databricks App | `sentrixdq` (`4f0fcbcd-b31d-4e71-90e4-c54b7545ca53`) | Keep existing app and service principal bindings |
| Lakebase Project | `sentrixdq-control` | Preserve existing project, branch, schema (`sentrixdq`), and app attachment |
| Lakebase Branch | `production` (`projects/sentrixdq-control/branches/production/endpoints/primary`) | Never delete or reset `production` |
| SQL Warehouse | `/sql/1.0/warehouses/228906ca4562d7b7` | Bound via `DATABRICKS_HTTP_PATH` |
| Control Catalog | `dq_bootstrap` | Bound via `DATABRICKS_DQ_CATALOG` |
| Workspace Source Path | `/Workspace/Users/rakeshreddy.bijjam@infoservices.com/sentrixdq-local` | Single deployment source directory under `--profile Personal` |

---

## 2. Pre-Deployment Validation Gate

Run all checks locally before staging or deploying:

```powershell
# 1. Backend syntax & Phase 1–9 regression suite
.\backend\.venv\Scripts\python.exe -m compileall -q .\backend\app
.\backend\.venv\Scripts\python.exe -m unittest `
  backend/tests/test_phase1_phase2_acceptance.py `
  backend/tests/test_phase3_acceptance.py `
  backend/tests/test_phase4_acceptance.py `
  backend/tests/test_phase5_acceptance.py `
  backend/tests/test_phase6_acceptance.py `
  backend/tests/test_phase7_acceptance.py `
  backend/tests/test_phase8_acceptance.py `
  backend/tests/test_phase9_acceptance.py -v

# 2. Frontend typecheck & production build
cd frontend
npx tsc --noEmit
npm run build
cd ..
```

---

## 3. Staging & Deployment Procedure

> **Important:** `frontend/dist` is gitignored, so `databricks sync` does not upload `deployment/local-app/frontend/dist`. Always upload `frontend/dist` separately using `databricks workspace delete` + `databricks workspace import-dir`.

```powershell
# 1. Stage backend app & fresh frontend bundle
Copy-Item .\backend\app\* .\deployment\local-app\backend\app\ -Recurse -Force
if (Test-Path .\deployment\local-app\frontend\dist) { Remove-Item .\deployment\local-app\frontend\dist -Recurse -Force }
New-Item -ItemType Directory -Path .\deployment\local-app\frontend\dist -Force | Out-Null
Copy-Item .\frontend\dist\* .\deployment\local-app\frontend\dist\ -Recurse -Force

# 2. Sync backend & config files to Workspace
databricks sync .\deployment\local-app `
  /Workspace/Users/rakeshreddy.bijjam@infoservices.com/sentrixdq-local `
  --profile Personal

# 3. Upload fresh frontend/dist bundle
databricks workspace delete `
  /Workspace/Users/rakeshreddy.bijjam@infoservices.com/sentrixdq-local/frontend/dist `
  --recursive --profile Personal

databricks workspace import-dir .\deployment\local-app\frontend\dist `
  /Workspace/Users/rakeshreddy.bijjam@infoservices.com/sentrixdq-local/frontend/dist `
  --overwrite --profile Personal

# 4. Ensure app compute is ACTIVE, then deploy SNAPSHOT
$app = databricks apps get sentrixdq --profile Personal | ConvertFrom-Json
if ($app.compute_status.state -ne "ACTIVE") {
  databricks apps start sentrixdq --profile Personal
}

databricks apps deploy sentrixdq `
  --source-code-path /Workspace/Users/rakeshreddy.bijjam@infoservices.com/sentrixdq-local `
  --mode SNAPSHOT `
  --profile Personal
```

---

## 4. Post-Deployment Smoke & Readiness Verification

Verify liveness, readiness, observability, security headers, and unknown API 404 behavior:

1. `GET /health` -> `200` (`{"status": "ok"}`)
2. `GET /ready` -> `200` (`application`, `workspace_identity`, `delta`, `sql_warehouse` checks)
3. `GET /api/admin/ops/status` (Super Admin) -> `200` (`metadata_cache`, `concurrency`, `lakebase`)
4. `GET /api/admin/diagnostics` (Super Admin) -> `200`
5. `GET /api/nonexistent` -> `404` (must not return `200` SPA fallback)
6. Check response headers include `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`, `Cache-Control: no-store` on `/api/*`, and `X-Correlation-ID`.

---

## 5. Rollback Procedures

### 5.1 Application Code Rollback (Databricks Apps Snapshot)

List recent deployments and redeploy the last known good workspace snapshot path:

```powershell
# 1. Inspect deployment history and find previous SUCCEEDED snapshot path
databricks apps list-deployments sentrixdq --profile Personal

# 2. Redeploy the previous known-good source snapshot
databricks apps deploy sentrixdq `
  --source-code-path /Workspace/Users/4f0fcbcd-b31d-4e71-90e4-c54b7545ca53/src/<PREVIOUS_DEPLOYMENT_ID> `
  --mode SNAPSHOT `
  --profile Personal
```

### 5.2 Runtime Safe-Mode Flag Rollback (`deployment/local-app/app.yaml`)

If an issue is isolated to a runtime subsystem, toggle the corresponding environment flag and redeploy:

| Environment Variable | Safe Rollback Value | Effect |
|---|---|---|
| `DQ_PERSIST_ASYNC` | `false` | Forces synchronous result persistence on request completion |
| `DQ_SPARK_EXECUTION_ENABLED` | `false` | Forces SQL warehouse execution path (disables Spark Connect routing) |
| `DQ_METADATA_CACHE_ENABLED` | `false` | Disables in-memory metadata cache (or use `POST /api/admin/cache/invalidate` live) |
| `DQ_MAX_CONCURRENT_EXECUTIONS` | `2` | Throttles simultaneous warehouse scans under heavy load |
| `LAKEBASE_INIT_SCHEMA` | `false` | Prevents startup DDL execution |

### 5.3 Lakebase State Protection & Recovery

- Never issue `DROP SCHEMA sentrixdq` or delete branch `production`.
- Before schema or control-plane migrations, create a copy-on-write recovery branch in `sentrixdq-control`:
  - `create_branch("pre-release-backup", source_branch="production", ttl_seconds=604800)`
- If data corruption occurs on a non-production test branch, delete the test branch (`delete_branch("<branch>")`) and re-branch cleanly from `production`.
