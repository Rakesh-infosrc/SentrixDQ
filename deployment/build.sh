#!/usr/bin/env bash
# Build React frontend and stage output for FastAPI static serving.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND="$ROOT/frontend"
DIST="$FRONTEND/dist"
APP_DIST="$ROOT/deployment/staging/frontend/dist"

echo "==> Building React frontend"
cd "$FRONTEND"
if [[ -f package-lock.json ]]; then
  npm ci
else
  npm install
fi
npm run build

echo "==> Staging frontend dist for Databricks App layout"
mkdir -p "$APP_DIST"
rm -rf "$APP_DIST"/*
cp -r "$DIST"/* "$APP_DIST/"

echo "==> Syncing app.yaml to repository root (required by Databricks source_code_path)"
cp "$ROOT/deployment/app.yaml" "$ROOT/app.yaml"

if [[ ! -f "$ROOT/requirements.txt" ]]; then
  echo "ERROR: missing $ROOT/requirements.txt (expected -r backend/requirements-databricks.txt)"
  exit 1
fi

echo "Build complete:"
echo "  Local FastAPI:  FRONTEND_DIST_PATH=$DIST"
echo "  Bundle root:    app.yaml + backend/ + frontend/dist/"
