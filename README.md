# DQ Demo — Databricks-Native Data Quality

A client preview of Data Quality governance: connect Databricks, browse tables in the Asset Catalog, configure DQ rules, run checks, and monitor health on the Dashboard.

## Architecture

The UI and API run locally during development. Backend persistence is **Databricks-native**:

| Layer | Where it lives |
|-------|----------------|
| Connection registry | Local bootstrap JSON + Delta `control.connections` |
| Workspace credentials | Encrypted local file + Delta `control.connection_secrets` |
| Rules, schedules, configs | Delta `config.*` tables (per connection catalog) |
| Execution results & history | Delta `results.*` tables |
| Artifacts | Unity Catalog Volumes |
| **Optional:** Delta file storage | Customer S3 bucket via `MANAGED LOCATION` (per connection) |

Databricks workspace tokens are **not** stored in `.env`. Each connection saves host, SQL warehouse HTTP path, and token through **Integrations**. An optional **Custom S3 root** per connection stores the DQ catalog’s Delta files in your bucket instead of Databricks default storage.

---

## How to start the application

You need **two terminals** — backend first, then frontend.

### 1. Backend (FastAPI) — port `8002`

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy and edit environment (first time only):

```powershell
Copy-Item .env.example .env
```

Generate a Fernet key and paste it into `CREDENTIALS_ENCRYPTION_KEY` in `.env`:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Start the API:

```powershell
uvicorn app.main:app --reload --port 8002
```

| URL | Purpose |
|-----|---------|
| http://localhost:8002/docs | OpenAPI / Swagger |
| http://localhost:8002/health | Health check |

### 2. Frontend (Vite + React) — port `8080`

```powershell
cd frontend
npm install
npm run dev
```

Open the UI at **http://localhost:8080**.

The Vite dev server proxies `/api` to `http://127.0.0.1:8002` (see `frontend/vite.config.ts`).

### 3. First-time Databricks setup

1. Open **Integrations** in the UI.
2. Create a Databricks connection.
3. **(Optional)** Set **Custom S3 root** — e.g. `s3://your-bucket/dq-demo/` — if you want DQ Delta tables in your own S3 bucket (see [Custom S3 storage](#custom-s3-storage-optional) below). Leave empty for Databricks default workspace storage.
4. Save **workspace host**, **SQL warehouse HTTP path**, and **personal access token**.
5. Click **Verify & provision backend** — the app validates the warehouse (and S3 path if set), then creates the DQ catalog, schemas, Delta tables, and UC Volumes.

### Troubleshooting startup

**Port 8002 already in use**

```powershell
netstat -ano | findstr :8002
```

With `uvicorn --reload`, a **child worker** may keep the port after the parent exits. List Python processes and stop the worker whose command line contains `spawn_main` or `uvicorn`:

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Select-Object ProcessId, CommandLine
Stop-Process -Id <worker_pid> -Force
```

**Second `uvicorn` instance fails immediately**

Error `only one usage of each socket address` means another backend is already running — use the existing one or free the port first.

**UI shows “Sources Disconnected”**

- Confirm backend is up (`http://localhost:8002/docs`).
- Hard-refresh the browser (Ctrl+Shift+R).
- Re-test the connection in Integrations if the Databricks token expired.

---

## Rule execution: Spark vs SQL

Rules run against the **real table** in your Databricks workspace (not in-memory sample data).

### Routing model

```
Table run
  ├── prepare batch once (SQL engine + optional Spark context)
  ├── DESCRIBE TABLE (column casing / metadata)
  └── for each enabled rule (sequential within the table):
        ├── Spark route  → Databricks Connect + GE on Spark DataFrame
        ├── SQL route    → SQL Warehouse (native SQL or Great Expectations)
        └── Spark error  → optional fallback to SQL (DQ_SPARK_FALLBACK_SQL)
```

| Setting | Default (`.env.example`) | Demo `.env` |
|---------|--------------------------|-------------|
| `DQ_SPARK_EXECUTION_ENABLED` | `false` | `true` |
| `DQ_SPARK_AUTO_ROUTING_ENABLED` | `true` | `true` |
| `DQ_SPARK_AUTO_ROUTING_MIN_RULES` | `5` | `5` |
| `DQ_SPARK_FALLBACK_SQL` | `true` | `true` |

**Auto-routing policy** (when Spark is enabled):

- Databricks datasource + compute config on the connection + **≥ 5 rules** in the run → Spark context is prepared; per-rule routing uses the allowlist.
- Fewer than 5 rules (e.g. single manual run) → **SQL only** for the whole run.
- `QueryExpectations` and custom SQL rules → **always SQL**.

### What runs on Spark vs SQL

**Spark** (27 expectations on the allowlist), including:

- `expect_column_values_to_not_be_null`, `expect_column_values_to_be_unique`
- `expect_column_values_to_be_between`, `expect_table_row_count_to_be_between`
- LIKE / regex / distinct-value checks (Phase 2e set)

**Always SQL**:

- `QueryExpectations` (custom SQL)
- `expect_table_columns_to_match_set` / `expect_table_columns_to_match_ordered_list` (schema metadata)
- `expect_select_column_values_to_be_unique_within_record`
- Statistical expectations (mean, median, stdev, KL divergence, …)

### Parallelism

| Scope | Behavior |
|-------|----------|
| **Rules within one table** | Sequential — one shared batch/DataFrame per table run |
| **Multiple scheduled tables** | Parallel — APScheduler thread pool (~10 workers) |
| **Manual “Run rule”** | Single rule; uses fast-manual path (skips some history/persist overhead) |

### Performance notes

- **SQL Warehouse** time dominates most rules (cold warehouse start, GE validator setup).
- **Schema-only rules** (column list match) are metadata checks but still go through the GE SQL path today — expect tens of seconds, not milliseconds.
- **Spark** shares one lazy DataFrame per table run; eligible rules avoid per-rule warehouse round-trips.
- Enable metrics: `DQ_EXEC_METRICS_ENABLED=true` — look for `[DQ_METRICS]` in backend logs.

Benchmark scripts:

```powershell
cd backend
python scripts/benchmark_table_execution.py --help
python scripts/benchmark_ux_latency.py
```

See also `docs/UX_LATENCY_BENCHMARK.md` and `docs/DQ_PHASE1_BENCHMARK_REPORT.md`.

---

## Custom S3 storage (optional)

By default, each Databricks connection provisions its DQ Unity Catalog using **Databricks-managed storage** in the workspace. No AWS setup is required.

To store DQ Delta tables in **your own S3 bucket**, configure storage **per connection** (not in `.env`).

### In the app

1. **Integrations** → select your Databricks connection → **Step 1 — Connection details**.
2. **Custom S3 root (optional):** enter a path with a trailing slash, e.g. `s3://dq-demo-dq-results/dq-demo/`.
3. Save workspace host, SQL warehouse HTTP path, and token → **Save draft**.
4. **Step 2 — Verify & provision backend** → **Verify & provision backend**.

The provisioner runs these checks when S3 is set:

| Stage | What it validates |
|-------|-------------------|
| SQL warehouse | Token and HTTP path work |
| S3 path format | `s3://bucket/prefix/` |
| External location | A Unity Catalog external location covers your path |
| Storage access probe | Temporary `CREATE CATALOG … MANAGED LOCATION` on your S3 |
| DQ provisioning | Creates the real DQ catalog (e.g. `dq_data_<id>`) on that path |

On success, the UI shows the catalog name and S3 path. On failure, remediation hints point to the failed stage.

Leave **Custom S3 root** empty to skip S3 validation and use Databricks default storage.

### What you need in AWS + Databricks (summary)

Custom S3 requires **four pieces** to work together:

```
S3 bucket + IAM role  →  Databricks account storage config  →  UC storage credential + external location  →  DQ Demo connection s3_root
```

| Layer | What to configure |
|-------|-------------------|
| **AWS** | S3 bucket, folder prefix, IAM role (trust policy + S3 permissions) |
| **Databricks account console** | Storage configuration pointing at the bucket + IAM role |
| **Databricks workspace** | Storage credential, external location (`s3://bucket/prefix/`), UC grants |
| **DQ Demo** | Same S3 path in **Custom S3 root** on the connection |

IAM trust policy templates for this repo live in [`aws_cli/`](aws_cli/) (`trust-policy-create.json`, `trust-policy-final.json`, `s3-permissions.json`).

### Full step-by-step guide

**[docs/S3_DATABRICKS_SETUP.md](docs/S3_DATABRICKS_SETUP.md)** — start-to-finish walkthrough:

- Part 1: AWS (bucket, IAM role, permissions)
- Part 2: Databricks account console (storage config)
- Part 3: Unity Catalog (storage credential, external location, grants, dry-run SQL)
- Part 4: DQ Demo connection and verify
- Checklist and common errors (`EXTERNAL_LOCATION_DOES_NOT_EXIST`, `Assume Role failed`, etc.)

> **Note:** `DATABRICKS_DQ_S3_ROOT` in `.env` is for bootstrap/admin scripts only. Per-connection storage is always set in **Integrations → Custom S3 root**.

---

## Local connection & config storage

### Backend (`backend/data/`)

These files support **local dev bootstrap**. They are gitignored — do not commit them.

| File | Purpose |
|------|---------|
| `databricks_connections.json` | Connection registry (id, name, catalog, **s3_root**, test status) |
| `databricks_credentials.json.enc` | **Encrypted** workspace tokens (Fernet key in `.env`) |
| `databricks_table_configs.json` | Optional rule/config mirror when `DATABRICKS_JSON_BOOTSTRAP=true` |

**Credential resolution order** (at runtime):

1. Local encrypted file (`databricks_credentials.json.enc`)
2. Delta `control.connection_secrets` in the connection catalog
3. Databricks Secret Scope (if configured)

With `DATABRICKS_JSON_BOOTSTRAP=false` (recommended for Delta-only mode), rules and schedules are **authoritative in Delta**; the JSON files are not dual-written.

Local SQLite (`backend/data-sentinel.db`) holds app metadata (users, teams, etc.) — not DQ results.

### Frontend (browser)

The UI caches metadata locally for faster reloads (no secrets):

| Storage | Key | Contents |
|---------|-----|----------|
| `sessionStorage` | `dq_connections_cache_v1` | Last fetched connection list |
| `sessionStorage` | `dq_catalog_tables_cache_v1` | Per-connection asset tree |
| `localStorage` | `dq_active_connection_id_v2` | Selected connection(s) per datasource |
| `localStorage` | `dq_selected_table` / `dq_selected_ds` | Last selected table and datasource |

Clear site data in the browser if connections look stale after backend changes.

---

## Environment

`backend/.env` — app-level settings only (no workspace tokens):

```env
PLATFORM=databricks
PORT=8002
DISABLE_AUTH=true
CREDENTIALS_ENCRYPTION_KEY=<fernet-key>
DATABRICKS_JSON_BOOTSTRAP=false
DQ_SPARK_EXECUTION_ENABLED=true
DQ_SPARK_AUTO_ROUTING_MIN_RULES=5
```

Full reference: `backend/.env.example`.

`frontend/.env` is optional (`VITE_DISABLE_AUTH`, `VITE_API_URL`). Defaults work for local dev.

---

## Validation

```powershell
cd backend
python -m pytest tests\test_databricks_platform_provider.py tests\test_ddl_ensure_cache.py
python -m ruff check --select F app tests
```

Live workspace check (temporary credential file with `server_hostname`, `http_path`, `access_token`):

```powershell
cd backend
python scripts\databricks_live_validation.py --credentials-file path\to\credentials.json --cleanup
```

---

## Related docs

| Doc | Topic |
|-----|-------|
| [backend/README.md](backend/README.md) | API entrypoint and scripts |
| **[docs/S3_DATABRICKS_SETUP.md](docs/S3_DATABRICKS_SETUP.md)** | **Custom S3 + Databricks Unity Catalog (full guide)** |
| [docs/UX_LATENCY_BENCHMARK.md](docs/UX_LATENCY_BENCHMARK.md) | UI/API latency analysis |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | Client demo walkthrough |
