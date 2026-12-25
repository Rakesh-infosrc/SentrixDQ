# Phase 3 — Secret Migration Report

## Objective

Remove production dependency on local encrypted credential files; use **Databricks workspace identity** and **Secret Scopes** only.

## Credential resolution order (production)

```mermaid
flowchart TD
    A[SQL / API request] --> B{workspace-native connection?}
    B -- yes --> C[x-forwarded-access-token OBO]
    C --> D{token available?}
    D -- no --> E[App Service Principal M2M]
    D -- yes --> F[Databricks SQL / REST]
    E --> F
    B -- legacy connection --> G[Delta connection_secrets ref]
    G --> H[Secret Scope REST fetch]
```

## Changes implemented

| Component | Change |
|-----------|--------|
| `control_plane_store.bootstrap_save_credentials` | Skipped when `USE_LOCAL_SECRETS=false` |
| `control_plane_store.bootstrap_load_credentials` | Returns `None` when `USE_LOCAL_SECRETS=false` |
| `DatabricksSecretsAdapter.save_secret` | Local encrypted write only when `local_secrets_allowed()` |
| `connection_registry.resolve_connection_credentials` | Workspace-native path via `resolve_sql_credentials()` (Phase 2) |
| `DatabricksSqlClient` | Auto workspace identity when no explicit token |
| `DatabricksWorkflowProvider` | Uses SP token from `get_service_principal_token()` |

## Secret Scope (legacy PAT connections)

For non-native legacy connections (dev only):
- `connection_registry.persist_connection_secret_ref` writes Delta `control.connection_secrets`
- PAT payload uploaded to scope `{prefix}_{connection_id}`
- Production native mode blocks manual PAT save (403)

## Files no longer used in PROD

| File | Status |
|------|--------|
| `backend/data/databricks_credentials.json.enc` | Not written when `USE_LOCAL_SECRETS=false` |
| `backend/data/local_secrets.json` | GCP dev only |
| `CREDENTIALS_ENCRYPTION_KEY` | Not required in App env for native mode |

## Required App configuration

- User authorization enabled (OBO token forwarding)
- `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` injected by Apps runtime
- `USE_LOCAL_SECRETS=false`

## Validation

```bash
pytest backend/tests/test_platform_phase3.py::test_bootstrap_save_credentials_blocked_in_prod -v
pytest backend/tests/test_workspace_identity.py -q
```

## Remaining gaps

| Item | Notes |
|------|-------|
| Automatic Secret Scope creation on App install | Still manual via connection test flow (legacy) |
| Rotate SP secrets | Databricks Apps managed |
| Encrypt connection_secrets.document_json at rest | UC managed storage |
