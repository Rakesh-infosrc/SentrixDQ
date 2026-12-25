# ADR-006: Production Performance Sign-Off

**Status:** Approved  
**Date:** 2026-06-24  
**Phase:** 6

## Problem statement

Phases 0–5 require a single rollout/rollback contract for production deployment.

## Current implementation

Feature flags per phase in `config.py` / `.env.example`; Performance Dashboard in `docs/DQ_PERFORMANCE_DASHBOARD.md`.

## Alternative solutions considered

1. **Big-bang enable all flags** — high rollback cost.
2. **Per-connection flag overrides** — future enhancement.
3. **Staged flag rollout documented in PERFORMANCE_DEPLOYMENT.md** — chosen.

## Why the selected approach was chosen

Independent rollback per optimization; no schema migrations required.

## Expected benefits

- Predictable production rollout order
- Documented regression budget enforcement

## Expected drawbacks

- Flag matrix complexity for operators

## Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Wrong flag combo | Medium | Deployment runbook + defaults |

## Rollback strategy

See `docs/production/PERFORMANCE_ROLLBACK.md`.
