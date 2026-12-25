# Data Sentinel — Databricks Apps Deployment Guide

## Overview

Data Sentinel runs as a single **Databricks App** process:

```
Browser → FastAPI (uvicorn) → /api/* APIs
                              → /frontend/dist static React SPA
```

No Cloud Run, no separate Vite server in production.

## Prerequisites

- Databricks workspace with **Apps** enabled
- Unity Catalog metastore
- SQL Warehouse (for metadata and GE SQL validation)
- Service principal with least-privilege grants on the DQ catalog
- Databricks CLI configured (`databricks auth login`)

## Build pipeline

```bash
# 1. Install backend deps (Databricks-only)
cd backend
pip install -r requirements-databricks.txt

# 2. Build React
cd ..
./deployment/build.sh

# 3. Validate bundle
cd deployment
databricks bundle validate
```

## App configuration

### `deployment/app.yaml`

Defines the uvicorn command and production environment variables. Key settings:

- `PLATFORM=databricks`
- `DATABRICKS_JSON_BOOTSTRAP=false` — no local JSON bootstrap in production
- `FRONTEND_DIST_PATH=/app/frontend/dist` — React build location in App container

Bind SQL warehouse and secrets via `valueFrom` (never hardcode secrets):

```yaml
env:
  - name: DATABRICKS_HTTP_PATH
    valueFrom: sql-warehouse
```

### `deployment/databricks.yml`

Asset bundle declaring the App resource and sync paths.

## Container layout

Expected runtime layout inside the Databricks App:

```
/app/
  backend/           # PYTHONPATH target
  frontend/dist/     # React production build
  app.yaml
```

Set `PYTHONPATH=/app/backend` if not using `deployment/start.sh`.

## Required environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `PLATFORM` | Yes | Must be `databricks` |
| `ENVIRONMENT` | Yes | `PROD` in production |
| `DATABRICKS_JSON_BOOTSTRAP` | Yes | `false` in production |
| `ENABLE_SQLITE_RULE_HISTORY_FALLBACK` | Yes | `false` in production |
| `USE_LOCAL_SECRETS` | Yes | `false` in production |
| `FRONTEND_DIST_PATH` | Recommended | Path to React `dist/` |
| `DATABRICKS_DQ_CATALOG` | Optional | Bootstrap catalog for readiness checks |
| `CREDENTIALS_ENCRYPTION_KEY` | Dev only | Not required when `USE_LOCAL_SECRETS=false` |

Databricks injects automatically: `DATABRICKS_HOST`, `DATABRICKS_APP_PORT`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`.

## Health and readiness

| Endpoint | HTTP | Meaning |
|----------|------|---------|
| `/health` | 200 | Process alive |
| `/ready` | 200 | Ready or degraded (warehouse checks skipped) |
| `/ready` | 503 | Delta or warehouse configured but unreachable |

## Rollback

```bash
databricks apps deploy <previous-version-id>
```

Or redeploy a prior Git tag through your CI pipeline.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Blank UI | `FRONTEND_DIST_PATH` points to built `index.html` |
| 503 on `/ready` | `DATABRICKS_DQ_CATALOG` exists and SP has `USE CATALOG` |
| API 500 on connections | Connection credentials saved via Integrations (Phase 2+ will use workspace identity) |
| Import errors | Install `requirements-databricks.txt` only |

## Next phases

- Phase 2: Workspace identity auth (remove PAT onboarding)
- Phase 3: UC-authoritative metadata migration
- Phase 4: Databricks Workflows scheduler
