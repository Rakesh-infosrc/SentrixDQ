# Phase 2 — Workspace Identity Summary

Phase 2 transforms Data Sentinel into a Databricks-native App: users open the installed App already authenticated via workspace identity. Manual PAT onboarding, workspace URL, and SQL warehouse HTTP path configuration are removed from the production path.

## Files Modified

### Backend (new)
- `backend/app/core/request_context.py` — per-request OBO token context
- `backend/app/middleware/workspace_identity.py` — captures forwarded headers
- `backend/app/services/databricks/workspace_identity.py` — SP/OBO tokens, UC discovery
- `backend/app/services/databricks/workspace_user_service.py` — JIT user + RBAC
- `backend/app/services/databricks/workspace_connection_service.py` — auto `workspace-native` connection
- `backend/app/api/routes_workspace.py` — `/api/workspace/config`, `/api/workspace/context`
- `backend/tests/test_workspace_identity.py` — Phase 2 unit/integration tests

### Backend (updated)
- `backend/app/core/config.py` — `WORKSPACE_IDENTITY_*` flags
- `backend/app/core/databricks_config.py` — `DATABRICKS_CLIENT_ID/SECRET`
- `backend/app/core/dependencies.py` — workspace user before JWT
- `backend/app/main.py` — middleware, workspace router, startup bind
- `backend/app/providers/databricks/connection_registry.py` — native credential path
- `backend/app/providers/databricks/secrets_adapter.py` — skip PAT for `workspace-native`
- `backend/app/api/routes_integrations_connections.py` — block manual onboarding
- `backend/.env.example`

### Frontend (platform UX only)
- `frontend/src/lib/demo-config.ts` — `DATABRICKS_NATIVE_BUILD`, `shouldSkipLocalAuth`
- `frontend/src/contexts/AuthContext.tsx` — workspace session via `/auth/me`
- `frontend/src/contexts/ConnectionContext.tsx` — fetch without JWT in native mode
- `frontend/src/components/auth/ProtectedRoute.tsx` — skip login redirect
- `frontend/src/components/app/AppSidebar.tsx` — hide Integrations nav
- `frontend/src/pages/Integrations.tsx` — read-only workspace status view
- `frontend/.env.example`

### Deployment
- `deployment/app.yaml`, `app.yaml` — `WORKSPACE_IDENTITY_ENABLED=true`

## Architecture Changes

| Before (Phase 1) | After (Phase 2) |
|------------------|-----------------|
| User saves PAT + host + http_path in Integrations | App auto-binds `workspace-native` connection |
| JWT login required | Databricks forwards user token; `/auth/me` resolves workspace user |
| `connection_registry` → local secrets / Secret Scope PAT | `resolve_sql_credentials()` → OBO user token or App SP |
| Manual connection CRUD | Blocked for `databricks` in native mode |
| `USE_LOCAL_SECRETS` for dev PAT cache | Production uses injected SP + forwarded OBO only |

Implicit connection id: **`workspace-native`**

## Authentication Flow

```mermaid
sequenceDiagram
    participant User
    participant DatabricksApps as Databricks Apps Proxy
    participant SPA as React SPA
    participant API as FastAPI
    participant WS as Workspace Identity
    participant UC as Unity Catalog API

    User->>DatabricksApps: Open installed App
    DatabricksApps->>SPA: Serve static UI (same origin)
    SPA->>API: GET /api/workspace/config
    API->>WS: is_workspace_identity_active()
    API-->>SPA: { native: true, connection_id }
    SPA->>API: GET /api/auth/me (no JWT)
    DatabricksApps->>API: x-forwarded-access-token header
    API->>WS: resolve_workspace_user_identity()
    WS->>UC: SCIM / Me (optional)
    API->>API: JIT user in control plane (background)
    API-->>SPA: { username, role, scopes }
    SPA->>API: GET /api/integrations/databricks/connections
    API->>API: ensure_workspace_connection()
    API-->>SPA: [workspace-native connected]
```

## Workspace Identity Flow

```mermaid
flowchart TD
    A[Request arrives] --> B{WORKSPACE_IDENTITY active?}
    B -- no --> C[Existing JWT auth path]
    B -- yes --> D[Middleware: capture x-forwarded-access-token]
    D --> E[Resolve workspace user from SCIM / headers]
    E --> F{User in RBAC store?}
    F -- yes --> G[Return User with existing scopes]
    F -- no --> H[JIT provision USER role + workspace-native scope]
    H --> G
    G --> I{SQL needed?}
    I --> J[Prefer OBO user token]
    J --> K{Token available?}
    K -- no --> L[App Service Principal M2M token]
    K -- yes --> M[Databricks SQL / UC APIs]
    L --> M
```

**Service Principal (App):** `DATABRICKS_CLIENT_ID` + `DATABRICKS_CLIENT_SECRET` (auto-injected) → OAuth client-credentials for control-plane operations.

**On-behalf-of (User):** `x-forwarded-access-token` from Databricks Apps proxy → data access under user UC grants.

## Expected User Experience

```
Install App → Open App → Already authenticated → Browse Catalog → Run Data Quality
```

No PAT, workspace URL, or HTTP path fields in production UI.

## Remaining Marketplace Blockers

| Blocker | Notes |
|---------|-------|
| SQL warehouse resource binding | `DATABRICKS_HTTP_PATH` must be bound via `app.yaml` `valueFrom: sql-warehouse` in live workspace |
| User authorization on App | Enable user authorization + required scopes in App manifest |
| Live E2E in workspace | Validate OBO token + UC discovery against real workspace |
| Control plane catalog provision | `dq_bootstrap` (or auto-detected catalog) must exist with control Delta tables |
| Marketplace listing assets | Screenshots, docs, support contacts |
| CI deploy to Databricks Apps | Automated bundle deploy + smoke test |
| Databricks CLI ≥ 0.229 | Required for `bundle validate` |

**Estimated marketplace readiness:** ~68/100 (up from ~52 after Phase 1).

## Testing Evidence

Run locally (dev simulate):

```bash
cd backend
set WORKSPACE_IDENTITY_ENABLED=true
set WORKSPACE_IDENTITY_DEV_SIMULATE=true
set DATABRICKS_HOST=adb-test.azuredatabricks.net
set DATABRICKS_HTTP_PATH=/sql/1.0/warehouses/test
set WORKSPACE_DEV_USERNAME=native.tester@example.com
pytest tests/test_workspace_identity.py -v
```

**Tests covered:**
- Workspace identity flag detection
- OBO header extraction
- Dev-simulate user identity
- `/api/workspace/config` public endpoint
- `/api/auth/me` without JWT
- Auto-bind `workspace-native` on connection list
- Block PAT save and manual connection create (403)
- Unity Catalog list API parsing

---

**Phase 3 not started.** Await approval before metadata consolidation, scheduler migration, or marketplace packaging.
