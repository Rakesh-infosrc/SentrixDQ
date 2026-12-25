# DQ Demo — Backend (FastAPI)

API entrypoint: `app/main.py` — run from the `backend/` directory.

**Full guide:** [../README.md](../README.md) (startup, Spark/SQL routing, local storage)

## Quick start

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env    # set CREDENTIALS_ENCRYPTION_KEY — see ../README.md
uvicorn app.main:app --reload --port 8002
```

| URL | Purpose |
|-----|---------|
| http://localhost:8002/health | Health |
| http://localhost:8002/docs | OpenAPI |

Frontend (separate terminal): `cd frontend && npm run dev` → http://localhost:8080

## Configuration

| File | Required? | Notes |
|------|-----------|-------|
| `backend/.env` | **Yes** | Fernet key, `PLATFORM=databricks`, Spark flags |
| `backend/data/databricks_connections.json` | Auto-created | Connection registry (gitignored — see `*.example.json`) |
| `backend/data/databricks_credentials.json.enc` | Auto-created | Encrypted tokens (gitignored) |
| `backend/app/data/local_secrets.json` | Local dev only | Plain-text secrets (gitignored — copy from `local_secrets.json.example`) |
| `frontend/.env` | No | Optional UI overrides |

See [../docs/SECURITY_CREDENTIALS.md](../docs/SECURITY_CREDENTIALS.md) for what must never be committed.

## Execution (Spark / SQL)

Controlled by `.env` flags — see [../README.md#rule-execution-spark-vs-sql](../README.md#rule-execution-spark-vs-sql).

- **SQL Warehouse** — default; all `QueryExpectations` and schema rules.
- **Spark** — Databricks Connect when `DQ_SPARK_EXECUTION_ENABLED=true` and table run has ≥ `DQ_SPARK_AUTO_ROUTING_MIN_RULES` rules; per-rule allowlist in `DQ_SPARK_RULE_ALLOWLIST`.
- Rules within a table run **sequentially**; scheduled tables run in parallel.

## Custom S3 (optional)

Per-connection **Custom S3 root** in Integrations (e.g. `s3://bucket/dq-demo/`) stores the DQ catalog’s Delta files in customer-managed S3 via Unity Catalog `MANAGED LOCATION`.

- **Empty S3 root** → Databricks default workspace storage (no AWS setup).
- **Full AWS + Databricks + app steps:** [../docs/S3_DATABRICKS_SETUP.md](../docs/S3_DATABRICKS_SETUP.md)
- **IAM policy templates:** [../aws_cli/](../aws_cli/)

## Scripts

| Script | Purpose |
|--------|---------|
| `scripts/benchmark_table_execution.py` | Table run timing (Spark/SQL metrics) |
| `scripts/benchmark_ux_latency.py` | API latency for major UI workflows |
| `scripts/validate_performance_rollout.py` | Phase rollout checks |
| `scripts/databricks_live_validation.py` | Live workspace smoke test |

## Related docs

- [../README.md](../README.md) — setup, execution model, local storage, custom S3
- [../docs/S3_DATABRICKS_SETUP.md](../docs/S3_DATABRICKS_SETUP.md) — configure S3 with Databricks (start to finish)
- [../docs/DEMO_SCRIPT.md](../docs/DEMO_SCRIPT.md) — client demo script
