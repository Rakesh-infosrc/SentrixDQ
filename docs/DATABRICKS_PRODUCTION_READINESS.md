# Databricks Provider Production Readiness

## Current Validation Status

Status: **blocked for live workspace validation**.

The validation harness ran successfully but did not attempt live Databricks
changes because no Databricks connection credentials were available from a user
connection. This is expected when the app has not yet saved a Databricks
connection through the Integrations UI.

Databricks workspace credentials should not be stored in `backend/.env`.

Generated report:

- `docs/DATABRICKS_LIVE_VALIDATION_REPORT.md`
- `docs/databricks_live_validation_report.json`

## Completed Hardening

- Added `backend/scripts/databricks_live_validation.py` for isolated live workspace validation.
- Added Delta queue reliability fields: `locked_until`, `claimed_by`, `attempt_count`, `max_attempts`, `last_error`.
- Added queue tests for ack idempotency, retry-to-poison, and expired-lock recovery.
- Added Databricks provider smoke tests.
- Added CI workflow with Ruff, provider smoke tests, and backend compile check.
- Added Ruff to `backend/requirements-dev.txt`.
- Added structured logs for queue publish/claim/poison events.
- Added UC Volume artifact write latency/failure logs.

## Architecture Gap Analysis

| Area | Current status | Gap |
| --- | --- | --- |
| Unity Catalog provisioning | DDL/provisioner implemented and wired to saved Databricks connection credentials | Needs live validation against real metastore permissions and workspace bindings |
| Managed S3 location | Provisioner supports `MANAGED LOCATION` | Needs validation for storage credential and external location policies |
| Databricks Secrets | Secret Scope adapter implemented | Needs live confirmation that workspace allows app-driven scope creation |
| Delta queue | Retry/poison/expired-lock behavior implemented | Needs concurrent live writer/consumer validation against Delta optimistic concurrency |
| Databricks Workflow | API trigger and scheduler adapter implemented | Needs real job creation/permission/throttling validation |
| UC Volumes | Files API adapter implemented | Needs large-file, overwrite, cleanup, invalid-path, and isolation validation |
| Results/snapshots | Delta-backed facades implemented | Needs full API E2E validation with live DQ execution |
| Observability | Initial structured logs added | Metrics export and dashboards still need production wiring |

## Operational Risks

- Databricks SQL Warehouse is not OLTP; hot UI paths must stay on summary and snapshot tables.
- Delta queue concurrency depends on optimistic transactions; high-concurrency worker behavior must be validated in the target workspace.
- Secret Scope creation may be restricted by workspace policy. A pre-created-scope mode may be required for enterprise clients.
- UC external locations require account-level storage credentials and grants; app-level tokens may not be allowed to create them.
- Workflow startup latency can affect scheduled DQ freshness if job clusters are used instead of warm/serverless compute.
- UC Volume Files API behavior can differ by cloud/workspace policy, especially around overwrite and directory listing.

## Production Readiness Checklist

- [ ] Set `PLATFORM=databricks` and optional naming defaults in `backend/.env`.
- [ ] Create a Databricks connection through the UI and save its workspace host, SQL warehouse path, and token as connection credentials.
- [ ] Run `python scripts/databricks_live_validation.py --env-file .env --output-dir ../docs --cleanup` after connection credentials are available.
- [ ] Confirm catalog, schemas, tables, volumes, and secret scopes are created in an isolated validation catalog.
- [ ] Run a full UI-backed connection onboarding flow with optional `s3_root`.
- [ ] Run a full Great Expectations table validation and verify Delta result rows.
- [ ] Validate dashboard widgets read summary/snapshot tables, not raw rule history.
- [ ] Run concurrent worker tests against the live Delta queue.
- [ ] Validate workflow retries, failure propagation, and API throttling behavior.
- [ ] Validate large artifact writes and cleanup in UC Volumes.
- [ ] Confirm service principal grants are least-privilege.
- [ ] Enable CI workflow in the remote repository.

## Recommended Remediation Items

1. Add a Databricks admin onboarding step that validates saved connection credentials and accepts pre-created storage credentials, external locations, and secret scopes.
2. Add conditional Delta `UPDATE`/`MERGE` based claiming for queue rows once live concurrency behavior is measured.
3. Add workflow creation/update APIs after confirming the client’s preferred job/cluster/serverless policy.
4. Add metrics counters and latency histograms for queue claims, retries, poison messages, artifact writes, and secret failures.
5. Add migration verification jobs comparing any local source counts to Databricks Delta target counts.
6. Add cleanup lifecycle policies for validation catalogs and UC Volume artifacts.
