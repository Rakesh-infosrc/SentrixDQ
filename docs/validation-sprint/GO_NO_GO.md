# Go / No-Go — Marketplace Submission

**Decision date:** 2026-07-03  
**Decision:** **NO-GO**  
**Phase 5 (Marketplace packaging):** **Do not proceed**

---

## Recommendation

**Do not submit Data Sentinel to Databricks Marketplace** until live workspace validation completes with **0 P0 failures** and **0 P0 blocked** items in the Production Validation Sprint.

---

## Rationale

### Automated sprint results (local)

```
10/15 passed | 0 failed | 5 P0 blocked
```

All five blocked items require a **deployed Databricks App** with bound SQL warehouse and real workspace credentials:

1. OBO authentication (real user token)
2. SQL Warehouse binding (live `/ready` checks)
3. Secret Scope access
4. Rule execution
5. Great Expectations execution

### Deployment blocker

The operator environment has **Databricks CLI 0.18.0** (legacy pip package). Bundle deploy and live App validation require **CLI v0.229+**. Workspace profile (`~/.databrickscfg`) is not configured.

### No production code defects

Local automated validation found **no P0 application defects**. The sprint harness required one fix (nested deployment JSON parsing) — validation infrastructure only.

---

## Conditions for GO

All of the following must be true:

| # | Condition | Evidence |
|---|-----------|----------|
| 1 | App deployed via `databricks bundle deploy` | Deploy log |
| 2 | Sprint `--live` exits 0 (no P0 failed/blocked) | `SPRINT_VALIDATION_RESULTS.json` |
| 3 | `/ready` shows `delta` + `sql_warehouse` **ok** | Screenshot `07-ready-checks.png` |
| 4 | Real workspace user in `/api/auth/me` | Screenshot `02-auth-me.png` |
| 5 | DQ run on sample table with GE results | Screenshot `05-rule-run.png` |
| 6 | Workflow orchestrator job succeeds | Screenshot `06-workflow-run.png` |
| 7 | Two-user RBAC scope test passes | QA sign-off |
| 8 | App restart + queue reclaim verified | QA sign-off |
| 9 | JSON logs visible in App runtime | `evidence/logs/app-runtime.jsonl` |

---

## Approved next steps

1. **Operator:** Upgrade Databricks CLI, configure workspace auth, deploy App
2. **Operator:** Complete live checklist in `LIVE_VALIDATION_REPORT.md`
3. **Operator:** Capture screenshots and logs per `evidence/README.md`
4. **Re-run sprint:** `python backend/scripts/sprint_workspace_validation.py --live --base-url <url> --write-reports`
5. **Request approval** for Phase 5 (Marketplace packaging) only after sprint exit code **0**

---

## Explicitly out of scope (frozen)

- New features
- Refactoring
- API changes
- UI redesign
- Marketplace listing assets

---

**Status: STOP — awaiting live workspace validation and explicit approval for Phase 5.**
