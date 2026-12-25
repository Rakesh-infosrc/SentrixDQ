# Architecture — Databricks-Native DQ Demo

## Purpose

DQ Demo is a standalone client preview for Databricks-backed data quality governance. The UI remains unchanged while backend persistence and orchestration are Databricks-native.

## Components

| Layer | Components |
|-------|------------|
| Frontend | React + Vite + shadcn/ui |
| Backend | FastAPI API with `PLATFORM=databricks` |
| Databricks | Unity Catalog, Delta tables, UC Volumes, Secret Scopes, Workflows |
| External storage | Optional connection-level `s3_root` for managed catalog storage |

## Connection Flow

```text
User
  -> React UI
  -> FastAPI
  -> saved Databricks connection credentials
  -> Databricks SQL Warehouse / REST APIs
  -> Unity Catalog catalog, schemas, Delta tables, volumes
```

## Storage Layout

- `control`: users, sessions, connections, connection scopes, connection secret references
- `config`: table configs, rules, schedules
- `catalog`: discovered assets and visible tables
- `results`: rule results, run summaries, incidents
- `snapshots`: dashboard, lineage, drilldown, and widget snapshots
- `scheduler`: Delta-backed queue and schedule metadata
- `audit`: audit logs
- `artifacts`: UC Volumes for failed samples and run artifacts

## Credential Model

Databricks workspace credentials are not stored in `.env`. They are saved per connection through the Integrations UI and used to provision objects in that connection's workspace.
