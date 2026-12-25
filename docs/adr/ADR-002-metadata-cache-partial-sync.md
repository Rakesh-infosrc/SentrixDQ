# ADR-002: Metadata TTL Cache and Partial Rule Sync

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 2

## Problem statement

Every table run re-read config from Delta; post-run metadata sync rewrote all `config.rules` rows.

## Current implementation

`load_table_config` → Delta read; `_sync_rules_delta` DELETE-all + re-insert when no `rule_ids_to_sync`.

## Alternative solutions considered

1. **Redis cache** — stronger cross-process consistency; optional later via existing `REDIS_ENABLED`.
2. **Full rewrite always** — simple but O(n) rules per save/run.
3. **In-process TTL + partial sync** — chosen; invalidation on writes.

## Why the selected approach was chosen

Prepare-phase warehouse reads drop on warm cache; rule save on large tables syncs only changed `rule_id`s.

## Expected benefits

- ≥50% faster cached config load
- ≥60% fewer post-run metadata statements
- Targeted `delete_rule_rows` on rule delete

## Expected drawbacks

- Stale reads within TTL window (default 60s)
- Memory bounded by entry count per connection

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Stale config | Medium | TTL + invalidate on every write |
| Missed rule delete | High | `delete_rule_rows` + integration tests |

## Rollback strategy

`DQ_METADATA_CACHE_ENABLED=false`, `DQ_PARTIAL_RULE_SYNC=false`.
