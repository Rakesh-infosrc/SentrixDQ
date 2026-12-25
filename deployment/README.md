# Data Sentinel — Deployment Package

This folder contains everything required to deploy Data Sentinel as a **Databricks App** (FastAPI + React static bundle).

## Layout

```
deployment/
  app.yaml              # Databricks App runtime (command + env)
  databricks.yml        # Asset bundle definition
  start.sh              # Local production-mode startup script
  build.sh              # Build React and stage frontend/dist
  requirements.txt      # Production Python deps (Databricks-only)
  env.production.example
  README.md
```

## Quick start

### 1. Build frontend

```bash
./deployment/build.sh
```

This runs `npm run build` and copies output to `deployment/staging/frontend/dist`.

### 2. Local production-mode run

```bash
chmod +x deployment/start.sh
./deployment/start.sh
```

Open `http://localhost:8002` (or `DATABRICKS_APP_PORT` if set).

### 3. Deploy to Databricks Apps

Prerequisites:

- [Databricks CLI v0.229+](https://docs.databricks.com/dev-tools/cli/) (not the legacy `databricks-cli` 0.18 pip package)
- Workspace with Apps enabled
- Service principal with UC grants (see [DEPLOYMENT_GUIDE](../docs/migration/DEPLOYMENT_GUIDE.md))

```bash
# Validate deployment package locally
python deployment/validate_deployment.py --live

# Workspace bundle validate (requires CLI v0.229+)
databricks bundle validate -f deployment/databricks.yml
databricks bundle deploy -f deployment/databricks.yml -t dev
```

## Environment variables

See `env.production.example` and [DEPLOYMENT_GUIDE](../docs/migration/DEPLOYMENT_GUIDE.md).

Production defaults:

| Variable | Value |
|----------|-------|
| `PLATFORM` | `databricks` |
| `DATABRICKS_JSON_BOOTSTRAP` | `false` |
| `ENABLE_SQLITE_RULE_HISTORY_FALLBACK` | `false` |
| `USE_LOCAL_SECRETS` | `false` |
| `FRONTEND_DIST_PATH` | `/app/frontend/dist` |

## Health endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /health` | Liveness — process is up |
| `GET /ready` | Readiness — Delta + SQL Warehouse when configured |

## GitHub → Databricks Apps

1. CI builds frontend (`deployment/build.sh`)
2. CI runs backend tests with `requirements-databricks.txt`
3. Release workflow deploys bundle via `databricks bundle deploy`

See `.github/workflows/backend-ci.yml` and [DEPLOYMENT_GUIDE](../docs/migration/DEPLOYMENT_GUIDE.md).
