# Phase 3 — Scheduler Migration Report

## Objective

Production scheduling runs via **Databricks Workflows**; **APScheduler** remains for local development only.

## Mode matrix

| Environment | `ENABLE_BACKGROUND_SCHEDULER` | Scheduler backend |
|-------------|------------------------------|-----------------|
| Local DEV | `true` | APScheduler (`table_scheduler.py`) |
| Databricks PROD App | `false` | Databricks Workflow + Delta queue |

Detection: `app.services.platform.native_mode.use_apscheduler()` / `use_workflow_scheduler()`.

## Production flow

```mermaid
sequenceDiagram
    participant WF as Databricks Workflow Job
    participant Orch as dq_orchestrator.py
    participant API as FastAPI /workflows/tick
    participant Delta as scheduler.queue
    participant DQ as dq_runner

    WF->>Orch: Scheduled (hourly cron)
    Orch->>API: POST + X-Scheduler-Token
    API->>API: publish_due_table_runs()
    API->>Delta: enqueue READY messages
    API->>API: process_queue_batch()
    API->>API: POST /scheduler/trigger/table (localhost)
    API->>DQ: run_table_checks()
```

## Components

| File | Role |
|------|------|
| `deployment/workflows/dq_orchestrator.py` | Job task — HTTP client to App tick endpoint |
| `deployment/databricks.yml` | `data-sentinel-dq-orchestrator` job (hourly) |
| `backend/app/services/databricks/workflow_scheduler.py` | Due schedule evaluation, queue publish, HTTP trigger |
| `backend/app/api/routes_scheduler.py` | `POST /api/scheduler/workflows/tick` |
| `backend/app/providers/databricks/queue_adapter.py` | `scheduler.queue` Delta table |
| `backend/app/services/scheduler/table_scheduler.py` | APScheduler — **dev only** |

## Schedule registration

When a user saves a schedule in the UI:
- **Dev:** `schedule_table_job()` registers APScheduler cron job.
- **Prod:** `register_schedule_for_workflow()` persists to Delta (`config.schedules`); execution driven by Workflow tick.

## Required configuration

| Variable | Purpose |
|----------|---------|
| `SCHEDULER_SECRET_TOKEN` | Secures `/scheduler/trigger/table` and `/scheduler/workflows/tick` |
| `DATABRICKS_DQ_WORKFLOW_NAME` | Job name (`data-sentinel-dq-orchestrator`) |
| `DATABRICKS_DQ_WORKFLOW_JOB_ID` | Optional — trigger job on schedule CRUD |

## APScheduler explicitly disabled paths

- `main.py` startup — checks `use_apscheduler()` before `start_scheduler()`
- `schedule_table_job()` — early return when workflow mode active
- `routes_scheduler.py` — table trigger allowed when `use_workflow_scheduler()` even if `ENABLE_BACKGROUND_SCHEDULER=false`

## Remaining gaps

| Item | Notes |
|------|-------|
| Cron expression evaluation in workflow tick | Daily HH:MM supported; complex cron deferred to Workflow quartz schedule |
| Anomaly scheduler | Still APScheduler-only — migrate in Phase 4 |
| Lineage nightly refresh | Still APScheduler-only when enabled |
| Workflow job → App URL in same workspace | Requires `SCHEDULER_SECRET_TOKEN` on job cluster env |

## Validation

```bash
pytest backend/tests/test_platform_phase3.py::test_schedule_table_job_uses_workflow_path -v
```
