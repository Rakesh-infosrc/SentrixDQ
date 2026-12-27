<!-- SentrixDQ | Done by Bijjam Rakesh Reddy | Contributors: Bijjam Rakesh Reddy & Gokulakrishnan | Powered by Info Services (https://www.infoservices.com/) -->
<div align="center">

![SentrixDQ — Databricks-Native Data Quality & Observability](docs/assets/sentrixdq-hero.svg)

<br/>

[![Powered by Info Services](https://img.shields.io/badge/Powered_by-Info_Services-0EA5E9?style=for-the-badge)](https://www.infoservices.com/)
[![Databricks Apps](https://img.shields.io/badge/Databricks_Apps-OBO_Native-FF3621?style=for-the-badge&logo=databricks&logoColor=white)](docs/DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md)
[![Lakebase Postgres](https://img.shields.io/badge/Lakebase-Serverless_Postgres-10B981?style=for-the-badge&logo=postgresql&logoColor=white)](docs/ARCHITECTURE.md)
[![Delta Lake](https://img.shields.io/badge/Unity_Catalog-Delta_%26_Volumes-06B6D4?style=for-the-badge&logo=delta&logoColor=white)](docs/ARCHITECTURE.md)
[![Apache Spark](https://img.shields.io/badge/Compute-SQL_%26_Spark-E25A1C?style=for-the-badge&logo=apachespark&logoColor=white)](docs/ARCHITECTURE.md)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](backend/README.md)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](backend/README.md)
[![React](https://img.shields.io/badge/Frontend-React_%2B_Vite-61DAFB?style=for-the-badge&logo=react&logoColor=0F172A)](frontend/package.json)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](frontend/tsconfig.json)
[![Tailwind CSS](https://img.shields.io/badge/UI-Tailwind_%2B_shadcn%2Fui-38BDF8?style=for-the-badge&logo=tailwindcss&logoColor=white)](frontend/tailwind.config.ts)

</div>

**SentrixDQ** is an enterprise Data Quality (DQ) and Observability control plane built natively for **Databricks Apps**, **Unity Catalog**, and **Databricks Lakebase**. It unifies connection onboarding, catalog discovery, rule authoring (Live SQL Profiling, Natural Language, ODCS contracts, CSV/XLSX), Spark/SQL rule execution, weighted scorecards, incident remediation, RBAC governance, and freshness/schema-drift intelligence.

![SentrixDQ Command Center Dashboard](docs/assets/dashboard-command-center.png)

---

## Core Capabilities

| Service / Domain | Technologies | Key Capabilities |
|---|---|---|
| **Connections & Identity** | Databricks Apps OBO · Secret Scopes | Dual **Workspace Identity (OBO)** and encrypted **Manual Connections** (Databricks SQL Warehouse, AWS Athena, ClickHouse, PostgreSQL); automated Unity Catalog provisioning; scoped DB/schema/table visibility. |
| **Unity Catalog Discovery** | Databricks REST · SQL Warehouse | Multi-level catalog, schema, table/view, and column metadata discovery with connection-scoped isolation and TTL metadata caching. |
| **Rule Copilot & Contracts** | Live SQL · NLP · ODCS v3 · GX | Built-in Great Expectations & custom SQL checks, bounded live SQL profiler, English-to-rule synthesis, ODCS YAML/JSON import, rule versioning, and lifecycle states. |
| **Execution Engine** | SQL Warehouse · Databricks Connect | Dual **SQL Warehouse** & **Spark Connect** routing, bounded concurrency controls (`429 Retry-After`), async job tracking, quarantine row export, and PySpark code export. |
| **Dashboards & Reporting** | Recharts · Delta Snapshots | Platform Health Score, 30d/7d trend curves, weighted DQ scorecards by metric and severity, table drilldowns, and CSV/JSON scorecard exports. |
| **Alerts & Remediation** | Teams · Slack · PagerDuty · Webhooks | Policy-based quality gates with cooldown suppression, duplicate-safe incident lifecycle (`OPEN` → `INVESTIGATING` → `RESOLVED`), ownership assignment, and audit trail. |
| **Governance & RBAC** | SCIM · Lakebase · Delta Audit | `SUPER_ADMIN` / `ADMIN` / `USER` enforcement across tables, connections, and dashboards; self-service access reviews; secret masking; immutable audit logs. |
| **Advanced DQ Intelligence** | `DESCRIBE DETAIL` · MAD Stats · UC Lineage | **Data Freshness SLA** monitoring, **Schema Drift Detection** with impacted-rule mapping, multivariate row anomaly detection, trend regression, and lineage blast radius. |

---

## Production Architecture

![SentrixDQ Production Architecture](docs/assets/production-architecture.svg)

### How Each Service Works Together (End-to-End Flow)

1. **Step 1 — Databricks Identity & React SPA:** Users sign in through Databricks Apps SSO / OBO token forwarding and interact with the React + Vite UI to browse catalogs, profile live tables, lock schema baselines, or run quality checks.
2. **Step 2 — FastAPI Control Plane (`sentrixdq`):** Authenticates requests, checks RBAC catalog/table access, acquires a bounded execution slot (`HTTP 429` with `Retry-After` if saturated), and serves cached metadata using stale-while-revalidate policies.
3. **Step 3 — SQL Warehouse & Spark Connect Compute:** Runs Great Expectations checks, custom SQL rules, Delta freshness (`DESCRIBE DETAIL`), schema drift checks, and MAD multivariate anomaly scoring directly against the warehouse or external connectors.
4. **Step 4 — Scoring, Quarantine & Quality Gates:** Computes weighted DQ scores, isolates failing rows, deduplicates Incidents V2, fires Teams/Slack/PagerDuty alerts, and blocks CI/CD gates on SLA breaches.
5. **Backing Storage & Security Guard:**
   - **Databricks Lakebase (`sentrixdq-control` / `production`):** Stores transactional OLTP state with 50-minute OAuth token rotation and copy-on-write branching.
   - **Unity Catalog (`dq_bootstrap`) & UC Volumes:** Stores authoritative `config.*`, `results.*`, `control.*`, `snapshots.*`, `audit.*` Delta tables and `failed_samples_volume` artifacts.
   - **Secret Scopes & Redaction:** Encrypts credentials at rest, masks secrets on reads, enforces `nosniff`/`SAMEORIGIN`/`no-store` headers, and redacts sensitive query parameters from logs.

---

## Platform Walkthrough

### 1. Asset Catalog, Live Profiling & Insights
Browse Unity Catalog databases and schemas, inspect live column null rates and bounds, run freshness SLA checks, detect schema drift against locked baselines, and evaluate downstream lineage impact.

![Asset Catalog Overview and Live Schema Explorer](docs/assets/asset-catalog-overview.png)

### 2. AI Rule Copilot & Contract Studio
Generate validated DQ and IoT rules without manual CSV exports via **Live Table Profile**, **Natural Language**, **ODCS Contracts**, or **CSV/Excel** uploads.

![AI Rule Copilot and Contract Studio](docs/assets/ai-rule-studio.png)

### 3. Multivariate Row Anomaly Detection & Trend Alerts
Score rows against grouped baselines (`baseline_by`) or temporal trends (`baseline_over_time`) using robust MAD Z-scores with per-feature attribution.

![Grouped and Time-Trend Row Anomaly Detection](docs/assets/row-anomaly-detection.png)

### 4. Alerts, Quality Gates & Integrations
Configure cooldown-protected notification channels and blocking pipeline gates, and onboard Databricks Workspace Identity or external warehouses through the 4-step wizard.

![Alerts and Quality Gates Center](docs/assets/alerts-and-gates.png)

![Databricks Integrations Setup Wizard](docs/assets/databricks-integrations.png)

---

## Repository Structure

```text
.
├── app.yaml                     # Root Databricks App runtime config
├── requirements.txt             # Root Python dependencies for App runtime
├── backend/
│   ├── app/                     # FastAPI routes, execution engines, providers, RBAC & insights
│   ├── tests/                   # Phase 1–9 acceptance, provider, and Lakebase test suites
│   └── .env.example             # Local development environment template
├── frontend/
│   ├── src/                     # React + TypeScript + Tailwind + shadcn/ui application
│   └── dist/                    # Built SPA assets served by FastAPI
├── deployment/
│   ├── local-app/               # Staged Databricks App package (app.yaml, backend, frontend/dist)
│   ├── workflows/               # Databricks Workflow scheduler definitions
│   └── validate_deployment.py   # Pre-deploy package & configuration validator
└── docs/
    ├── assets/                  # Glassmorphic SVG banners, architecture diagram, logo & screenshots
    ├── ARCHITECTURE.md          # Component & storage layout overview
    ├── DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md  # Production deploy, health & rollback SOP
    ├── SECURITY_CREDENTIALS.md  # Credential handling & secret hygiene guide
    ├── DEMO_SCRIPT.md           # Client walkthrough & troubleshooting checklist
    └── migration/DEPLOYMENT_GUIDE.md        # App container & environment reference
```

---

## Production Deployment & Health Endpoints

In production ([deployment/local-app/app.yaml](deployment/local-app/app.yaml)), SentrixDQ runs as a single `uvicorn` process serving `/api/*` and the compiled React SPA (`./frontend/dist`):

- `PLATFORM=databricks`, `ENVIRONMENT=PROD`
- `WORKSPACE_IDENTITY_ENABLED=true`, `USE_LOCAL_SECRETS=false`, `DATABRICKS_JSON_BOOTSTRAP=false`
- `ENDPOINT_NAME=projects/sentrixdq-control/branches/production/endpoints/primary`

See **[docs/DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md](docs/DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md)** for full staging, `databricks sync`, `frontend/dist` upload, snapshot deployment, and rollback commands.

| Endpoint | Access | Purpose |
|---|---|---|
| `GET /health` | Public | Fast process liveness check (`Cache-Control: no-store`). |
| `GET /ready` | Public | Readiness probe verifying Workspace Identity, Delta catalog, and SQL Warehouse. |
| `GET /health/lakebase` | Public | Fast (4s bounded) Lakebase Postgres connectivity and branch latency check. |
| `GET /api/admin/ops/status` | `SUPER_ADMIN` | Live metadata cache hit ratio, execution concurrency slot metrics, and Lakebase status. |
| `GET /api/admin/diagnostics` | `SUPER_ADMIN` | End-to-end check across `secret_store`, `config_store`, `results_store`, and cache/concurrency stats. |
| `POST /api/admin/cache/invalidate` | `SUPER_ADMIN` | Clear all or prefix-matched metadata cache entries with audit logging. |

---

## Local Development Quick Start

### 1. Backend (`http://localhost:8002`)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Generate a Fernet key and set CREDENTIALS_ENCRYPTION_KEY in backend/.env:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
uvicorn app.main:app --reload --port 8002
```

### 2. Frontend (`http://localhost:8080`)

```powershell
cd frontend
npm install
npm run dev
```

Vite proxies `/api` requests automatically to `http://127.0.0.1:8002`.

---

## Security & Configuration Highlights

- **Security Headers:** All responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Permissions-Policy`. API responses enforce `Cache-Control: no-store`.
- **Credential Redaction:** Passwords, tokens, and routing keys are masked on read; sensitive query parameters (`token`, `secret`, `password`, `api_key`, etc.) are redacted from `GET /api/admin/api-calls`.
- **Secret Hygiene:** Never commit `.env`, `local_secrets.json`, `*.enc`, or `credentials.json`. See **[docs/SECURITY_CREDENTIALS.md](docs/SECURITY_CREDENTIALS.md)**.

---

## Validation & Test Suites

```powershell
# Backend compile + acceptance & core suites
$env:PYTHONPATH = "$PWD\backend"
.\backend\.venv\Scripts\python.exe -m compileall -q .\backend\app
.\backend\.venv\Scripts\python.exe -m unittest `
  backend/tests/test_phase1_phase2_acceptance.py `
  backend/tests/test_phase3_acceptance.py `
  backend/tests/test_phase4_acceptance.py `
  backend/tests/test_phase5_acceptance.py `
  backend/tests/test_phase6_acceptance.py `
  backend/tests/test_phase7_acceptance.py `
  backend/tests/test_phase8_acceptance.py `
  backend/tests/test_phase9_acceptance.py `
  backend/tests/test_extended_dq_features.py `
  backend/tests/test_lakebase_provider.py -v

# Frontend TypeScript & Vite production build
cd frontend
npx tsc --noEmit
npm run build
cd ..

# Deployment package validation
.\backend\.venv\Scripts\python.exe deployment/validate_deployment.py
```

---

## Documentation Index

| Document | Description |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System layers, Unity Catalog schemas, and credential flow |
| [docs/DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md](docs/DEPLOYMENT_AND_ROLLBACK_RUNBOOK.md) | Production deploy checklist, protected resources, and snapshot/flag rollback |
| [docs/SECURITY_CREDENTIALS.md](docs/SECURITY_CREDENTIALS.md) | Secret storage policy and local credential setup |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | Step-by-step product walkthrough and troubleshooting Q&A |
| [docs/migration/DEPLOYMENT_GUIDE.md](docs/migration/DEPLOYMENT_GUIDE.md) | Container layout and required environment variables |
| [backend/README.md](backend/README.md) | Backend service entrypoint and operational scripts |

---

<div align="center">

**Powered by [Info Services](https://www.infoservices.com/)** · Engineered by **Bijjam Rakesh Reddy** & **Gokulakrishnan**

</div>
