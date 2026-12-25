# Platform Abstraction Layer

Cloud-agnostic foundation for Data Sentinel platform hosting (secrets, queues, blobs, metadata).

## Layering

```
Business logic (services/, api/, workers/)
        ↓
Platform interfaces (app/platform/interfaces/, repositories/)
        ↓
Provider adapters (app/providers/databricks/, app/providers/gcp/)
        ↓
Platform SDKs — ONLY inside providers/
```

## Rules

1. **Do not** add platform SDK imports in:
   - `app/api/`
   - `app/services/` (except `services/gcp/` during migration)
   - `app/workers/`
   - `app/core/` (except bootstrap wiring)

2. **Allowed** SDK locations:
   - `app/providers/databricks/**`
   - `app/providers/gcp/**`
   - `app/services/gcp/**` (legacy; shrink over time)
   - `app/services/lineage/extractors/**` (warehouse data sources)
   - `app/services/integrations/**` (warehouse connectors)
   - `app/services/dependency/gcp_checker.py` (schedule dependency checker)

3. New persistence code must go through `get_platform_container()` or `store_factory`.

4. `PLATFORM=databricks` is the Databricks-native backend mode.

## Entry points

- `from app.platform.factory import get_platform_container`
- `from app.core.container import get_platform_container` (alias)
- `from app.core.container import get_snapshot_repository` (governance snapshots)
- `from app.services.platform.store_factory import get_secret_store` (legacy; delegates to container)

## Migration status

| Component | Interface | GCP adapter | Business logic migrated |
|-----------|-----------|-------------|-------------------------|
| Secrets | ✅ | ✅ | via store_factory only |
| Blob / results | ✅ | ✅ | via store_factory only |
| Queue | ✅ | ✅ | publish (2A) + worker subscribe/pull (2C) |
| AI | ✅ | ✅ | not yet |
| Users | ✅ | ✅ | auth path migrated (Wave 2B) |
| Snapshots | ✅ | ✅ | governance + widget paths (2D/2E) |
| Apps / Teams / Access / Incidents | ✅ | ✅ | metadata routes/services (Wave 2E) |
| Config store | — | legacy module | not yet |
| Workers | — | — | transport migrated (2C); snapshot TTL via repo (2D) |

See `docs/PLATFORM_PHASE2_WAVE_PLAN.md` for the next migration wave.

## Guardrails

Run the boundary checker from `backend/`:

```bash
python scripts/check_platform_boundaries.py          # report grandfathered violations
python scripts/check_platform_boundaries.py --strict # fail CI when violations remain
```

`ruff.toml` documents banned APIs; full path-aware enforcement is in the script above.
