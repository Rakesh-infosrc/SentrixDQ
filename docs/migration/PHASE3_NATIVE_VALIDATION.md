# Phase 3 — Native Runtime Validation Report

## Harness

`backend/scripts/validate_native_runtime.py`

```bash
# Configuration-only (no running App)
cd backend
python scripts/validate_native_runtime.py

# Live HTTP probes
python scripts/validate_native_runtime.py --live --base-url https://<your-app-url>
```

## Checks performed

### Configuration flags (always)
| Check | Expected in PROD |
|-------|------------------|
| `delta_only_mode` | `true` |
| `local_secrets_allowed` | `false` |
| `use_apscheduler` | `false` |
| `use_workflow_scheduler` | `true` |
| `is_native_production` | `true` |

### Workspace identity
| Field | Requirement |
|-------|-------------|
| `workspace_identity.active` | `true` when deployed as Databricks App |
| `host_set` | `DATABRICKS_HOST` injected by runtime |
| `http_path_set` | `DATABRICKS_HTTP_PATH` from sql-warehouse binding |

### Live endpoints (`--live`)
| Path | Expected |
|------|----------|
| `/health` | 200 |
| `/ready` | 200 |
| `/api/workspace/config` | `{ native: true, connection_id: workspace-native }` |

## SQL Warehouse binding

Add to `app.yaml` (Databricks Apps manifest):

```yaml
env:
  - name: DATABRICKS_HTTP_PATH
    valueFrom: sql-warehouse
resources:
  - name: sql-warehouse
    sql_warehouse:
      id: <warehouse-id>
```

Phase 3 validator reports `http_path_set: false` until this binding is configured in the live workspace.

## Real Databricks Apps deployment validation

Dev simulation (`WORKSPACE_IDENTITY_DEV_SIMULATE`) validates code paths only. **Marketplace sign-off requires:**

1. Deploy bundle: `databricks bundle deploy -f deployment/databricks.yml`
2. Bind SQL warehouse in App settings
3. Enable user authorization on the App
4. Open App URL — confirm `/api/auth/me` returns workspace user without JWT
5. Browse Catalog via header picker — UC catalogs listed
6. Run `validate_native_runtime.py --live --base-url <app-url>`
7. Trigger Workflow job manually — confirm `/api/scheduler/workflows/tick` returns `queued` / `processed`

## Deployment validation integration

Existing harness: `python deployment/validate_deployment.py --live`

Recommended CI step after deploy:
```bash
python backend/scripts/validate_native_runtime.py --live --base-url "$APP_URL"
```

## Evidence (local unit tests)

```
pytest tests/test_platform_phase3.py tests/test_workspace_identity.py -q
```

Exit code 0 = platform layer tests pass. Live workspace E2E is a **manual / CI deploy gate** documented above.
