# Phase 4 — Security Validation Report

## Authentication & identity

| Control | Validation | Result |
|---------|------------|--------|
| Workspace Identity enabled | `WORKSPACE_IDENTITY_ENABLED=true` in prod profile | PASS |
| OBO user resolution | `/api/auth/me` without JWT returns workspace user | PASS (simulate) |
| JWT bypass in prod | `DISABLE_AUTH=false` in validation profile | PASS |
| Multi-user isolation | Distinct users from forwarded headers | PASS |

## Credential handling

| Control | Validation | Result |
|---------|------------|--------|
| Local encrypted PAT file disabled | `bootstrap_load_credentials` returns None | PASS |
| `USE_LOCAL_SECRETS=false` | `local_secrets_allowed()` false in PROD | PASS |
| Manual PAT onboarding blocked | `POST /integrations/databricks/connections` → 403 | PASS |
| Workspace-native credential save blocked | Phase 2 test (403) | PASS |

## Scheduler & automation

| Control | Validation | Result |
|---------|------------|--------|
| Workflow tick requires token | `POST /workflows/tick` without header → 401 | PASS |
| Table trigger requires token | `POST /trigger/table` without header → 401 | PASS |
| `SCHEDULER_SECRET_TOKEN` | Skipped in readiness until configured | DOCUMENTED |

## RBAC & permissions

| Control | Local | Live workspace |
|---------|-------|----------------|
| Super-admin PAT create blocked | PASS | Re-verify |
| Connection scope filtering | Not fully exercised (no SQL) | Test USER vs ADMIN |
| Dashboard scope | API reachable | UI scope test |

## Secret Scope (live only)

| Check | Status |
|-------|--------|
| App SP can read `control.connection_secrets` | Pending live |
| User OBO cannot read other users' PATs | N/A (PAT removed) |
| Scope prefix `dq_*` isolation | Pending live |

## Data plane

| Check | Status |
|-------|--------|
| SQL access uses user OBO token for data | Design validated |
| Control plane uses SP when OBO unavailable | Design validated |
| No secrets in `app.yaml` plaintext | PASS (valueFrom pattern documented) |

## Findings

**No P0 security defects** found in local production-profile validation.

**P0 live gaps:**
1. Confirm real OBO token propagation from Databricks Apps proxy
2. Configure `SCHEDULER_SECRET_TOKEN` via secret scope (not env plaintext in shared logs)
3. Validate non-admin user cannot access out-of-scope tables

## Hardening recommendations (pre-Marketplace)

- Bind `SCHEDULER_SECRET_TOKEN` via Databricks secret reference
- Enable App user authorization with minimum required scopes
- Run penetration test on `/api/scheduler/*` from external network (should 401)
