# Databricks Control Plane Migration

## Goal

Unity Catalog Delta tables are the **primary** read/write path for control-plane
entities. Local JSON/encrypted files remain **development bootstrap fallbacks only**
(controlled by `DATABRICKS_JSON_BOOTSTRAP=true`, default on).

## Target tables (per connection catalog)

| Schema | Table | Entity |
|--------|-------|--------|
| `control` | `connections` | Connection metadata |
| `control` | `connection_scopes` | Catalog/table scope |
| `control` | `connection_secrets` | Secret Scope references |
| `config` | `table_configs` | Table DQ configuration |
| `config` | `rules` | Denormalized rule rows (synced on config write) |
| `config` | `rule_parameters` | Reserved (DDL only; not yet split) |
| `config` | `schedules` | Table schedules |

Each onboarded connection uses **`{catalog_name}.control.*`** and
**`{catalog_name}.config.*`** where `catalog_name` is derived from the connection
name (`dq_{connection_name}`).

## Modified files

| File | Role |
|------|------|
| `app/providers/databricks/control_plane_store.py` | **New** — Delta CRUD, catalog discovery, bootstrap I/O |
| `app/providers/databricks/legacy/connections_store.py` | Delta-primary connections + scopes |
| `app/providers/databricks/legacy/config_store.py` | Delta-primary table configs + rules sync |
| `app/providers/databricks/legacy/schedule_store.py` | Connection-scoped schedules in Delta |
| `app/providers/databricks/connection_registry.py` | Delta-first metadata + Secret Scope credentials |
| `app/providers/databricks/secrets_adapter.py` | Delta + Secret Scope primary; bootstrap mirror |
| `scripts/migrate_control_plane_to_delta.py` | **New** — JSON → Delta migration |
| `tests/test_control_plane_delta.py` | **New** — unit tests |

## Migration strategy

### Phase 1 — Dual-write (current)

1. All writes go to **Delta first** (when credentials + catalog exist), then mirror to JSON bootstrap.
2. All reads try **Delta first** (catalog discovery + fan-out), then JSON bootstrap.
3. Credentials: **Secret Scope + `control.connection_secrets`** first, bootstrap `.enc` fallback.

### Phase 2 — Run migration script

```bash
cd backend
python scripts/migrate_control_plane_to_delta.py --dry-run
python scripts/migrate_control_plane_to_delta.py
python scripts/migrate_control_plane_to_delta.py --verify-only
```

### Phase 3 — Disable JSON bootstrap (production)

```bash
DATABRICKS_JSON_BOOTSTRAP=false
```

Remove or archive:

- `data/databricks_connections.json`
- `data/databricks_table_configs.json`
- `data/databricks_credentials.json.enc`

## Read / write paths (after migration)

### connections

| | Path |
|---|------|
| **Read** | `list_connections_delta()` → `{catalog}.control.connections` → JSON fallback |
| **Write** | `write_connection_delta()` + `bootstrap_put_connection()` |

### connection_scopes

| | Path |
|---|------|
| **Read** | `read_scope_delta()` → `{catalog}.control.connection_scopes` → connection doc fallback |
| **Write** | `write_scope_delta()` + connection doc mirror |

### connection_secrets

| | Path |
|---|------|
| **Read** | `control.connection_secrets` → Secret Scope REST → bootstrap `.enc` |
| **Write** | Secret Scope upload → `control.connection_secrets` → bootstrap `.enc` |

### table_configs + rules

| | Path |
|---|------|
| **Read** | `list_table_configs_delta()` / `read_table_config_delta()` → JSON fallback |
| **Write** | `write_table_config_delta()` + `_sync_rules_delta()` → JSON mirror |

API continues to expose rules inside `config_json.rules[]` (unchanged contract).

### schedules

| | Path |
|---|------|
| **Read** | `list_schedules_delta()` / `read_schedule_delta()` per connection catalog |
| **Write** | `write_schedule_delta()` with resolved `connection_id` |

## Validation checklist

- [ ] `python scripts/migrate_control_plane_to_delta.py --verify-only` shows non-zero counts
- [ ] Integrations: list / create / test / save credentials / save scope
- [ ] Rules tab: list rules, add rule, batch add, delete rule
- [ ] Schedule tab: get / post / delete schedule
- [ ] Dashboard governance loads with `DATABRICKS_JSON_BOOTSTRAP=false` (after migration)
- [ ] Second Databricks connection: data isolated per catalog
- [ ] `pytest tests/test_control_plane_delta.py tests/test_connection_registry.py -q`

## Remaining non-Databricks persistence (post migration)

| Store | Location | Notes |
|-------|----------|-------|
| Widget snapshots | `{catalog}.snapshots.*` | Delta; may use bootstrap catalog in some paths |
| Results / summaries | `{catalog}.results.*` | Delta via connection-scoped repos |
| Anomaly rules/observations | `kv_document_store` → bootstrap catalog | **Not migrated in this change** |
| Dashboard lineage | `kv_document_store` | **Legacy bootstrap catalog** |
| Users / teams / apps / incidents | `{catalog}.control.*` / `results.*` | Partially connection-scoped |
| Local SQLite | `data-sentinel.db` | Used when `PLATFORM!=databricks` |
| Encrypted bootstrap | `databricks_credentials.json.enc` | Optional dev fallback |
| JSON bootstrap | connections + table_configs JSON | Optional dev fallback |

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABRICKS_JSON_BOOTSTRAP` | `true` | Mirror/read fallback JSON files |
| `DATABRICKS_DQ_CATALOG_PREFIX` | `dq` | Catalog discovery prefix |
| `DATABRICKS_SECRET_SCOPE_PREFIX` | `dq` | Secret Scope naming |

**Removed dependencies for control-plane CRUD:** `DATABRICKS_DQ_CATALOG`, `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN` (no longer required for connections, configs, schedules, or credentials after migration + bootstrap disabled).
