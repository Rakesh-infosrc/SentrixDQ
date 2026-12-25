# ADR-001: SQL Client Pooling and MERGE for Control Plane

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 1

## Problem statement

Control-plane CRUD used DELETE+INSERT (2 Delta transactions per row) and opened a new SQL Warehouse session per statement.

## Current implementation

`DatabricksSqlClient.execute()` / `fetch_*()` in `sql_client.py`; upserts in `control_plane_store.merge_row`, `delta_store.upsert`, `connection_registry`.

## Alternative solutions considered

1. **SQLAlchemy pool for all paths** — already used for rule SQL execution; does not cover `DatabricksSqlClient` repositories.
2. **Append-only + OPTIMIZE** — fewer conflicts but higher small-file cost; deferred.
3. **In-connector pool + MERGE INTO** — chosen for control plane scope.

## Why the selected approach was chosen

~50% statement reduction per upsert; connection reuse across repository calls within a request. Results tables deferred to Phase 4.

## Expected benefits

- ≥20% CRUD latency reduction
- Connection reuse ratio target ≥70% under pooled workloads
- 2→1 statements per control-plane upsert

## Expected drawbacks

- Pool idle timeout complexity
- MERGE semantics must match DELETE+INSERT parity

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Stale pooled connection | Medium | 300s idle TTL; close on error |
| MERGE unsupported | Low | `DQ_SQL_MERGE_ENABLED=false` fallback |

## Rollback strategy

`DQ_SQL_POOL_ENABLED=false`, `DQ_SQL_MERGE_ENABLED=false`. No migrations.
