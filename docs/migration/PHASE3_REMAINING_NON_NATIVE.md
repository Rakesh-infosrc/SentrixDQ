# Phase 3 — Remaining Non-Native Components

Components **not migrated** in Phase 3 (intentionally out of scope per constraints).

## Backend

| Component | Location | Notes |
|-----------|----------|-------|
| Rule engine / GE | `dq_runner.py`, GE adapters | Unchanged by design |
| Dashboard business logic | `routes_dashboard.py`, serving layer | Unchanged |
| Anomaly APScheduler | `anomaly_scheduler.py` | Still in-process; prod disabled via env |
| Lineage APScheduler | `lineage_scheduler.py` | Optional cron; prod disabled |
| GCP provider path | `providers/gcp/*` | Legacy multi-cloud; not used in Databricks App |
| Firestore lineage store | `services/gcp/*` | GCP-only |
| `kv_document_store` global docs | `dq_bootstrap` anomalies/lineage | Consolidation deferred |
| KPI job SQLite | `kpi_job_store.py` | Low-traffic dev artifact |
| Per-connection UC catalogs | `dq_data_{suffix}` | Tenant isolation — not merged into single catalog |
| Cron schedule evaluation | `workflow_scheduler._is_due` | Daily HH:MM only in tick; full cron via Workflow quartz |

## Frontend

| Component | Notes |
|-----------|-------|
| `TablesRules.tsx` business logic | Unchanged; still accepts `connection_id` query param |
| `Dashboard.tsx` | Unchanged |
| Connection picker | Shown in non-native mode only |
| Integrations PAT wizard | Hidden in workspace-native mode (Phase 2) |
| Snowflake / BigQuery UI | Stripped via `DATABRICKS_ONLY_DEMO` flag |

## Deployment / Ops

| Item | Status |
|------|--------|
| Marketplace listing assets | Not started |
| Automated bundle deploy in CI | Partial — validate only |
| Workflow job cluster sizing per workspace | Template in `databricks.yml` — needs workspace validation |
| `SCHEDULER_SECRET_TOKEN` in App + Job secrets | Manual setup |
| Root `app.yaml` sync with `deployment/app.yaml` | build.sh |

## Data artifacts (dev only)

| Path | Production |
|------|------------|
| `backend/data/databricks_connections.json` | Excluded from prod behavior when `DATABRICKS_JSON_BOOTSTRAP=false` |
| `backend/data/databricks_table_configs.json` | Dev mirror only |
| `backend/data-sentinel.db` | In-memory stub in prod |
| `backend/rule_results.db` | Disabled when fallback flag false |

## Marketplace blockers (P0 → P1)

1. **Live workspace E2E** — OBO auth, UC browse, DQ run, workflow tick
2. **SQL warehouse `valueFrom` binding** in deployed App manifest
3. **`SCHEDULER_SECRET_TOKEN`** configured on App and Workflow job
4. **Workflow job smoke test** after bundle deploy
5. **Listing assets** — screenshots, support, privacy policy
6. **Databricks CLI ≥ 0.229** for bundle validate in CI

**Estimated readiness: ~78/100**
