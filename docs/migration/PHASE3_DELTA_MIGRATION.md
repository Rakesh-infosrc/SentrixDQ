# Phase 3 — Delta Migration Report

## Objective

Unity Catalog Delta is the **single source of truth** for connection metadata, scopes, configs, schedules, and results in production.

## Changes Implemented

### Connection registry
| Component | Before | After (PROD) |
|-----------|--------|--------------|
| `registry_put_connection` | Always wrote `databricks_connections.json` | Writes `{catalog}.control.connections` via `write_connection_delta_platform` only |
| `bootstrap_list_connections` | JSON file | Delegates to `list_connections_delta` |
| `bootstrap_get_connection` | JSON file | Reads Delta `control.connections` by id |
| `bootstrap_delete_connection` | JSON file | Deletes Delta row |
| `list_connections_delta` | Stub → JSON | Queries platform catalog with datasource filter |

### Table configs
Already Delta-primary; JSON mirror gated by `DATABRICKS_JSON_BOOTSTRAP` (unchanged).

### Credentials cache
| Function | PROD behavior |
|----------|---------------|
| `bootstrap_save_credentials` | No-op when `USE_LOCAL_SECRETS=false` |
| `bootstrap_load_credentials` | Returns `None` when `USE_LOCAL_SECRETS=false` |

### SQL client
`DatabricksSqlClient()` without explicit args resolves workspace identity credentials automatically.

## Platform catalog

Default: `DATABRICKS_DQ_CATALOG` (e.g. `dq_bootstrap`).

Tables used:
- `control.connections`
- `control.connection_scopes`
- `control.connection_secrets`
- `config.table_configs`, `config.schedules`, `config.rules`
- `scheduler.queue`, `scheduler.job_runs`

## Migration path for existing workspaces

1. Run `python backend/scripts/migrate_control_plane_to_delta.py` (one-shot JSON → Delta).
2. Set `DATABRICKS_JSON_BOOTSTRAP=false` in App env.
3. Verify `list_connections_delta` returns expected rows.
4. Archive `backend/data/databricks_connections.json` from production bundles (exclude via `.gitignore` / bundle sync excludes).

## SQLite

Production App already uses in-memory SQLite stub for `data-sentinel.db` when `ENABLE_SQLITE_RULE_HISTORY_FALLBACK=false`. Rule history reads/writes go through Delta repositories.

## Validation

```bash
pytest backend/tests/test_platform_phase3.py::test_registry_put_connection_skips_json_when_delta_only -v
pytest backend/tests/test_platform_phase3.py::test_list_connections_delta_reads_platform_catalog -v
```

## Remaining Delta gaps

| Item | Status |
|------|--------|
| Multi-catalog connection scan (tenant catalogs beyond platform catalog) | Partial — iterates platform catalog; per-connection catalogs still used for tenant data |
| `kv_document_store` global namespaces on bootstrap catalog | Documented in CONTROL_PLANE_MIGRATION.md — Phase 4 |
| Remove `backend/data/*.json` from dev laptops used as prod | Operational |
