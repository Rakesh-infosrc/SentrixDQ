# Metadata Serving Layer

Delta Lake remains the **only** persistent storage. The Metadata Serving Layer is an in-process (Memory) cache-aside read path with stale-while-revalidate, single-flight refresh, and write-through updates on Delta mutations.

## Architecture

```
FastAPI → Store/Repository → MetadataCacheService → Memory (or Redis stub)
                                    ↓
                            BackgroundRefreshExecutor
                                    ↓
                            Delta via SQL Warehouse
```

## Configuration

See `backend/.env.example` for all `DQ_CACHE_*` variables. Master switch: `DQ_METADATA_CACHE_ENABLED`.

## Cache keys

Centralized in `app/services/cache/metadata/keys.py`. Examples:

- `connections:list:databricks`
- `table_config:DEV:databricks:schema.table:connection_id`
- `execution_summary:{connection_id}:{table}`

## Invalidation

Write-through on successful Delta MERGE/DELETE in store layer (`invalidation.py`). TTL is a safety net only.

## Operations

- Diagnostics: `GET /api/admin/diagnostics` → `metadata_cache` section (super-admin).
- Benchmark: `python scripts/benchmark_metadata_cache.py --phase after --warm 3`
- Warmup: `DQ_CACHE_WARM_ON_STARTUP=true` (non-blocking background thread).

## Migration

`app/services/platform/metadata_cache.py` is a shim delegating to `MetadataCacheService`. Import from `app.services.cache.metadata` for new code.
