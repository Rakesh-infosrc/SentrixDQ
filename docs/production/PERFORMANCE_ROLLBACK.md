# Performance Rollback Runbook

Independent feature flags — no schema migrations required.

| Flag | Set to | Effect |
|------|--------|--------|
| `DQ_SQL_POOL_ENABLED` | `false` | New connection per SQL statement |
| `DQ_SQL_MERGE_ENABLED` | `false` | DELETE+INSERT upserts |
| `DQ_METADATA_CACHE_ENABLED` | `false` | Always read config from Delta |
| `DQ_PARTIAL_RULE_SYNC` | `false` | Full rule table DELETE+rewrite |
| `DQ_PERSIST_ASYNC` | `false` | Synchronous bulk persist in API path |
| `DQ_SPARK_RESULT_PERSIST_ENABLED` | `false` | SQL-only results (default) |
| `DQ_BULK_PERSIST_ENABLED` | `false` | Per-rule inline writes (legacy) |

## Full rollback

```env
DQ_SQL_POOL_ENABLED=false
DQ_SQL_MERGE_ENABLED=false
DQ_METADATA_CACHE_ENABLED=false
DQ_PARTIAL_RULE_SYNC=false
DQ_PERSIST_ASYNC=false
DQ_SPARK_RESULT_PERSIST_ENABLED=false
```

Restart backend. No data migration needed.

## Verify rollback

- CRUD and table runs succeed
- `[DQ_METRICS]` present if `DQ_EXEC_METRICS_ENABLED=true`
- History tab shows runs (may be slower)
