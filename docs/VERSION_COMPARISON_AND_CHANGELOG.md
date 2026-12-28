# SentrixDQ — Version Change Log & Old vs. New Comparison Document

| Field | Details |
| :--- | :--- |
| **Product** | SentrixDQ (formerly *Data Sentinel*) |
| **Author & Contributors** | Bijjam Rakesh Reddy · Contributors: Bijjam Rakesh Reddy & Gokulakrishnan |
| **Organization** | Powered by [Info Services](https://www.infoservices.com/) |
| **Baseline (Old Version)** | Commit `fd4bf6b` (2026-12-25) — Initial release |
| **Current (New Version)** | Commit `ed46371` (2026-12-27) — Marketplace-ready SentrixDQ v2.x |
| **Overall Repository Delta** | `400 files changed` — `14,045 insertions(+)`, `41,904 deletions(-)` (streamlined, faster, production-hardened) |

---

## 1. Executive Summary: What Changed?

Between the initial release (`fd4bf6b`) and the current production release (`ed46371`), the application evolved from a heavy multi-page prototype (*Data Sentinel*) into **SentrixDQ**: a lightweight, Databricks-native, Marketplace-ready Data Quality & Observability Control Plane backed by **Unity Catalog**, **Databricks Lakebase (Serverless Postgres)**, **OBO Workspace Identity + Manual Connections**, **Advanced DQ Intelligence**, and a redesigned **shadcn/ui + Tailwind CSS** interface.

```mermaid
flowchart LR
    subgraph OLD["Old Version (fd4bf6b — Legacy Prototype)"]
        O1["Data Sentinel Branding"]
        O2["Workspace-Only Blockers & Missing granted_scopes DDL"]
        O3["Heavy Multi-Page UI (KPIValidation 3090 lines, WarRoom, Legacy Anomalies, Redundant Admin Pages)"]
        O4["SQLite / Heavy Unbounded Cache & Unused Notebooks/Docs"]
        O5["Static Pass/Fail Only (No Freshness, Drift, Lineage Impact, or Bounded Concurrency)"]
    end

    subgraph NEW["New Version (ed46371 — SentrixDQ v2.x Production)"]
        N1["SentrixDQ Brand, Marketplace SVG Logo & Info Services Attribution"]
        N2["Dual Workspace Identity (OBO) + Manual Connections + Owner RBAC + Inline Info Guides"]
        N3["Streamlined Tailwind + shadcn/ui + Color/Lottie Icons + Workspace Profile & Settings"]
        N4["Databricks Lakebase Provider (50m OAuth Rotation, CoW Branches) + Guarded Init"]
        N5["Phase 1-9 Enterprise Suite: Freshness SLA, Schema Drift, Lineage Blast Radius, 429 Concurrency, Incident V2"]
    end

    OLD -->|"2beb5c1 -> e38c0b5 -> ed46371"| NEW
```

---

## 2. Complete Version Evolution & Change List (By Release Stage)

### Stage A — UI Redesign, Custom Icons & Feature Upgrade (`2beb5c1`, 2026-12-26)
- **Modern UI Overhaul:** Re-themed core components (`AppHeader`, `AppSidebar`, `AppLayout`, buttons, cards, dialogs, tabs, inputs, tables) using **Tailwind CSS + shadcn/ui** styling.
- **Custom Colored & Animated Icons:** Added `frontend/src/components/icons/CustomIcons.tsx`, custom SVG micro-interaction icons (`micro-interaction-01` through `10`), and 30 Lottie analytics animations (`analytics-icons-01` through `30`), applying distinct semantic sidebar colors (Dashboard multi-color bar graph, Asset Catalog grass green, Alerts & Gates red, Integrations gold).
- **Integrations & Settings Enhancements:** Upgraded `Integrations.tsx`, `SuggestRulesPanel.tsx`, `QuarantineActionsTab.tsx`, and `RowAnomaliesTab.tsx`.

### Stage B — Databricks Lakebase Integration (`d688a72` → `636b0b6`, 2026-12-26)
- **Lakebase Serverless Postgres Provider (`backend/app/providers/databricks/lakebase.py`, 610+ lines):**
  - Added support for Databricks Apps runtime `ENDPOINT_NAME` (`projects/sentrixdq-control/branches/production/endpoints/primary`), `PGHOST`, `PGDATABASE`, `PGUSER`, `PGPORT`, `PGSSLMODE`.
  - Implemented **50-minute OAuth credential rotation** via `databricks-sdk` (`WorkspaceClient().postgres.generate_database_credential`).
  - Built **multi-branch copy-on-write isolation**, per-branch connection pooling, and graceful shutdown (`close_all_pools()` in `main.py`).
  - Added statement-by-statement idempotent DDL initialization with `LAKEBASE_INIT_SCHEMA` flag (`"true"` once for bootstrap, then reset to `"false"` in `636b0b6`).
- **Health & Dependencies:** Added `databricks-sdk` and `psycopg` dependencies (`a23ddbe`) and Lakehouse health check endpoint (`c170090`).

### Stage C — Phases 1–9 Consolidation, Codebase Cleanup & SentrixDQ Rebrand (`e38c0b5`, 2026-12-27)
- **Phase 1 & 2 — Connection Onboarding & Scoped Catalog Discovery:**
  - Added **Workspace Identity / Manual Connection** mode toggle in `Integrations.tsx` with owner-based RBAC (`_require_connection_access` in `routes_integrations_connections.py`).
  - Fixed `control_plane_store.py` (`_CONTROL_TABLES`) to include `granted_scopes`, preventing `[TABLE_OR_VIEW_NOT_FOUND]` errors.
  - Enabled user-controlled **Catalog / Schema / Table Scope Selection** (replacing random table binding), full catalog listing, double-confirmation connection delete, and per-field Credential `(i)` help popovers (Host, HTTP Path, Token).
- **Phase 3 & 4 — Rule Lifecycle, Versioning & Execution Reliability:**
  - Fixed React hook ordering in `Dashboard.tsx` (`bqChartSeries` `useMemo`) and memoized `refreshConnections` in `ConnectionContext.tsx` (`useCallback`).
  - Added Personal Settings dialog (Default Landing Page, Auto-Refresh Interval, Failed Sample Limit, Inline SQL Preview, Action Notifications, Query Cache clear) and fixed Workspace Profile modal alignment.
- **Phase 5 & 6 — Consolidated Alerts, Gates & Incident V2:**
  - Unified `AlertsCenter.tsx`, Incident V2 lifecycle tracking (`routes_incidents.py`, `incident_service_v2.py`), and `fail_pipeline` circuit-breaker gates (`routes_actions.py`, `actions_engine.py`).
- **Phase 7 — Unified Governance & RBAC (`GovernanceAccess.tsx`, `routes_users.py`, `routes_access.py`):**
  - Replaced scattered admin pages (`AccessRequests.tsx`, `AccessReviews.tsx`, `TeamManagement.tsx`, `SLAManagement.tsx`) with one cohesive `GovernanceAccess.tsx` view and tightened secret redaction.
- **Phase 8 — Advanced DQ Intelligence (`advanced_dq_insights.py`, `AdvancedInsightsTab.tsx`, `api-insights.ts`):**
  - Added **Data Freshness SLA** monitoring (`DESCRIBE DETAIL` + max timestamp), **Schema Drift Detection** with affected-rule mapping, **Trend Velocity & Run Anomaly Analysis**, **Dependency/Lineage Blast Radius**, and **`GERuleValidator`-checked recommendations**.
- **Phase 9 — Production Readiness & Major Lightweight Cleanup:**
  - Added bounded execution concurrency (`ExecutionConcurrencyController` returning `HTTP 429` with `Retry-After`) in `backend/app/services/execution/concurrency_control.py`.
  - Removed dead code, redundant UI wrappers, legacy anomaly/SLA/cache modules, benchmark JSON bloat, and obsolete migration/ADR docs (net reduction of **27,859+ lines** overall).
  - Consolidated tests into 13 focused acceptance and provider test suites in `backend/tests/`.
- **Marketplace Rebrand & Visual Architecture:**
  - Renamed product everywhere from *Data Sentinel* to **SentrixDQ**, added custom Marketplace SVG assets (`sentrixdq-logo.svg`, `sentrixdq-hero.svg`, `production-architecture.svg`), and rewrote `README.md` with walkthrough visuals.

### Stage D — Attribution & Watermarks (`ed46371`, 2026-12-27)
- Added visible **"Powered by Info Services"** attribution and contributor credits (**Bijjam Rakesh Reddy & Gokulakrishnan**) plus non-intrusive metadata/header watermarks across `README.md`, `routes_health.py` (`/health`), `main.py`, `index.html`, SVGs, and `Login.tsx` / `AppSidebar.tsx`.

---

## 3. Side-by-Side Comparison: Old Version vs. New Version

### 3.1 Architecture & Infrastructure

| Area | Old Version (`fd4bf6b`) | New Version (`ed46371`) | Impact |
| :--- | :--- | :--- | :--- |
| **Product Identity** | Data Sentinel (internal POC branding) | **SentrixDQ** with custom SVG logo, hero graphic & Info Services attribution | Marketplace-ready polish |
| **Control Plane DB** | File/Delta + legacy fallback paths; no Lakebase branch provider | **Databricks Lakebase** Serverless Postgres provider (`lakebase.py`) + Unity Catalog `dq_bootstrap` | Transactional speed + CoW branching + 50m OAuth rotation |
| **Control Tables DDL** | Missing `granted_scopes` from `_CONTROL_TABLES` init allowlist | All control tables (`connections`, `connection_secrets`, `connection_scopes`, `granted_scopes`) initialized cleanly | Eliminates `42P01` table-not-found server errors |
| **App Health Probes** | Basic checks | Dedicated `/health` (with attribution) + `/ready` + `/health/ge` + Lakehouse pool shutdown hooks | Reliable Databricks Apps lifecycle |
| **Concurrency Guard** | Unbounded parallel rule execution risk | `ExecutionConcurrencyController` enforcing global/per-table bounds (`429 Retry-After`) | Prevents SQL Warehouse overload |

### 3.2 Connections, Security & Identity

| Area | Old Version (`fd4bf6b`) | New Version (`ed46371`) | Impact |
| :--- | :--- | :--- | :--- |
| **Databricks Auth Modes** | Single rigid mode; manual onboarding blocked in workspace mode | Dual **Workspace Identity (OBO)** + **Manual Connection** toggle in `Integrations.tsx` | Works seamlessly both inside and outside Workspace OBO |
| **Connection Ownership** | Restricted strictly to Super Admin endpoints | Owner + Super Admin access model (`_require_connection_access`) with workspace-native guard | Safe self-service for engineers |
| **Catalog Scope Control** | Auto-connected random/limited catalogs without guided scoping | Interactive Catalog / Schema / Table tree selector + Refresh + clear UC permission guidance | Users see exact catalogs they own or need |
| **Credential UX** | Plain form fields | Inline `(i)` info helper guides showing exact Databricks token/path navigation steps + masked storage | Cuts onboarding friction |
| **Deletion Safety** | Blocked or brittle delete flow | Safe deletion with explicit double-confirmation dialog | Prevents accidental drops while unblocking cleanup |

### 3.3 Functional Capabilities (Phases 1–9)

| Capability | Old Version (`fd4bf6b`) | New Version (`ed46371`) |
| :--- | :--- | :--- |
| **Core Rule Engine** | GX + custom SQL + extended IoT checks | Retained & hardened + ODCS v2/v3 contract import + Live Profiler + PySpark EMR export |
| **Freshness Monitoring** | Basic rule-only timestamp checks | Dedicated **Freshness SLA Monitor** (`DESCRIBE DETAIL` + max-timestamp SLA engine in `advanced_dq_insights.py`) |
| **Schema Drift** | None (failures surfaced only when queries crashed) | **Schema Drift Detector** comparing current schema vs. saved baseline + listing **exact impacted rules** |
| **Lineage & Blast Radius** | Static lineage view | Integrated **Upstream/Downstream Blast Radius** & rule-impact correlation (`routes_lineage.py` + `advanced_dq_insights.py`) |
| **Governance & Incidents** | Split across 6+ pages (`Incidents.tsx`, `Teams.tsx`, `Applications.tsx`, `WarRoom.tsx`, `admin/*`) | Consolidated into **Governance & Access** (`GovernanceAccess.tsx`), **Alerts & Gates** (`AlertsCenter.tsx`), and **Incident V2** |
| **External Connectors** | Databricks + multi-engine connectors | Databricks SQL/Spark Connect + AWS Athena/Glue + ClickHouse Cloud + Aurora/RDS Postgres + Lakebase |

### 3.4 Frontend UI/UX & Codebase Footprint

| Metric / Area | Old Version (`fd4bf6b`) | New Version (`ed46371`) | Change |
| :--- | :--- | :--- | :--- |
| **Frontend Top-Level Pages** | 15+ bloated pages (including `KPIValidation.tsx` at 3,090 lines, `Applications.tsx`, `Teams.tsx`, `WarRoom.tsx`, `Settings.tsx`, 4 `admin/*` pages) | **8 focused pages** (`Dashboard`, `TablesRules`, `AlertsCenter`, `Integrations`, `GovernanceAccess`, `Login`, `Index`, `NotFound`) | Simpler navigation, much faster builds |
| **UI Component System** | Mixed unstyled defaults & 17 unused Radix/UI primitives | **32 clean shadcn/ui + Tailwind components** + custom `CustomIcons.tsx` + 30 Lottie/SVG icons | Modern glassy SaaS UX + lighter bundle |
| **Sidebar Icons** | Monochrome icons | Colored, context-specific icons (Multi-color Dashboard, Green Catalog, Red Alerts, Gold Integrations) | Instant visual scanning |
| **Frontend Stability Bugs** | Conditional hook placement error risk in `Dashboard.tsx`; un-memoized `refreshConnections` in `ConnectionContext.tsx`; misaligned Workspace Profile dialog | Hooks ordered safely above early returns; `useCallback` stabilized; Workspace Profile aligned; Personal Settings dialog populated with real controls | Zero React hook crashes or stale loops |
| **Repository Weight** | Cluttered with stale benchmark JSONs, PoC notebooks (`ge_spark_41_poc.py`), redundant cache/scheduler files, and 50+ superseded phase/ADR docs | **41,904 deleted lines** of dead code, stale docs, and redundant test scripts; retained **13 clean pytest/unittest acceptance suites** (`test_phase1_phase2_acceptance.py` .. `test_phase9_acceptance.py`, `test_lakebase_provider.py`, `test_extended_dq_features.py`, etc.) | Faster startup, sync, and maintenance |

---

## 4. Upgrade & Operational Notes for Engineers

1. **Lakebase Schema Initialization (`LAKEBASE_INIT_SCHEMA`):** New environments boot with `LAKEBASE_INIT_SCHEMA="true"` once to create the `sentrixdq` PostgreSQL tables statement-by-statement, then keep it set to `"false"` in `app.yaml` / `deployment/app.yaml` (matching commit `636b0b6`) for fast cold starts.
2. **Unified Governance Route:** Admin access requests, reviews, team scoping, and user RBAC now live cleanly inside [GovernanceAccess.tsx](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/frontend/src/pages/GovernanceAccess.tsx) instead of separate `/admin/*` pages.
3. **Production Deployment Path:** Changes flow cleanly via `frontend` build → `deployment/local-app` sync → Databricks Apps deployment (`sentrixdq`), backed by all Phase 1–9 acceptance tests in [backend/tests](file:///d:/KCF/LakeBase_poc/DQ-databricks-main/backend/tests).
