# Validation Sprint — Evidence Collection

Capture evidence during live workspace validation. **Do not commit credentials or tokens.**

## Screenshots

Save to `evidence/screenshots/` with naming:

| File | Capture |
|------|---------|
| `01-app-home.png` | Data Sentinel App loaded in workspace |
| `02-auth-me.png` | Browser devtools: `GET /api/auth/me` shows real workspace user |
| `03-catalog-picker.png` | Catalog → Schema → Table picker populated |
| `04-dashboard.png` | Dashboard KPI widgets |
| `05-rule-run.png` | Table rules + execution result |
| `06-workflow-run.png` | `data-sentinel-dq-orchestrator` job success |
| `07-ready-checks.png` | `GET /ready` with delta + sql_warehouse ok |

## Logs

- App runtime logs: export from Databricks Apps → Logs (save as `evidence/logs/app-runtime.jsonl`)
- Workflow job run output: `evidence/logs/orchestrator-run.txt`
- Sprint harness: `SPRINT_VALIDATION_RESULTS.json` (auto-generated)

## Timings

Recorded in `SPRINT_BENCHMARK_RESULTS.json` and per-check `duration_ms` in sprint results.

## Operator commands

```bash
# 1. Install Databricks CLI v0.229+ and configure workspace profile
databricks bundle validate -f deployment/databricks.yml
databricks bundle deploy -f deployment/databricks.yml -t dev

# 2. Live sprint against deployed App URL
export SPRINT_VALIDATE_BASE_URL=https://<app-url>
export SPRINT_OBO_TOKEN=<from-browser-session-if-needed>
export SCHEDULER_SECRET_TOKEN=<configured-on-app>
python backend/scripts/sprint_workspace_validation.py --live --base-url "$SPRINT_VALIDATE_BASE_URL" --write-reports

# 3. Workspace SQL/UC/secret checks (credentials file never committed)
python backend/scripts/sprint_workspace_validation.py --credentials-file ./creds.json --write-reports
```
