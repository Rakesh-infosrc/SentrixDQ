# Data Sentinel — Local Development

## Prerequisites

- Python 3.10+
- Node.js 18+
- `backend/.env` copied from `backend/.env.example`

## Backend

```bash
cd backend
pip install -r requirements-dev.txt   # includes Databricks deps + pytest
cp .env.example .env                  # if not already present
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8002
```

## Frontend (development)

```bash
cd frontend
npm install
npm run dev
```

Vite proxies `/api` to `http://127.0.0.1:8002` (see `frontend/vite.config.ts`).

## Local production-mode (single process)

Build React and serve via FastAPI (no Vite):

```bash
./deployment/build.sh
export FRONTEND_DIST_PATH="$(pwd)/frontend/dist"
./deployment/start.sh
```

Open `http://localhost:8002`.

## Environment variables (local)

| Variable | Local default | Notes |
|----------|---------------|-------|
| `PLATFORM` | `databricks` | Use `gcp` only for legacy stack |
| `DATABRICKS_JSON_BOOTSTRAP` | `false` in `.env.example` | Set `true` to use `backend/data/*.json` |
| `DISABLE_AUTH` | `true` (DEMO) | Skip login in demo mode |
| `CORS_ALLOW_ORIGINS` | `http://localhost:8080` | Vite dev server |
| `FRONTEND_DIST_PATH` | auto-detected | Override if needed |

## Databricks connection onboarding (current)

Workspace credentials are saved through **Integrations** UI (host, SQL warehouse path, PAT). Do not put tokens in `backend/.env`.

## Tests

```bash
cd backend
python -m pytest tests/test_databricks_platform_provider.py tests/test_platform_phase1.py -q
python scripts/check_platform_boundaries.py
```

## Requirements profiles

| File | Use |
|------|-----|
| `requirements-databricks.txt` | Databricks Apps / default |
| `requirements-gcp.txt` | GCP legacy extras |
| `requirements-dev.txt` | Local dev + CI |
