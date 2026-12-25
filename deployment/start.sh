#!/usr/bin/env bash
# Production-style startup for local validation and container entrypoints.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"

export PYTHONPATH="${PYTHONPATH:-}:$BACKEND"
export PLATFORM="${PLATFORM:-databricks}"
export DATABRICKS_JSON_BOOTSTRAP="${DATABRICKS_JSON_BOOTSTRAP:-false}"
export ENABLE_SQLITE_RULE_HISTORY_FALLBACK="${ENABLE_SQLITE_RULE_HISTORY_FALLBACK:-false}"

if [[ -z "${FRONTEND_DIST_PATH:-}" ]]; then
  if [[ -f "$ROOT/frontend/dist/index.html" ]]; then
    export FRONTEND_DIST_PATH="$ROOT/frontend/dist"
  elif [[ -f "/app/frontend/dist/index.html" ]]; then
    export FRONTEND_DIST_PATH="/app/frontend/dist"
  fi
fi

PORT="${DATABRICKS_APP_PORT:-${PORT:-8002}}"

cd "$BACKEND"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
