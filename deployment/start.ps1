# PowerShell startup script for Windows local production-mode validation.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"

$env:PYTHONPATH = if ($env:PYTHONPATH) { "$env:PYTHONPATH;$Backend" } else { $Backend }
$env:PLATFORM = if ($env:PLATFORM) { $env:PLATFORM } else { "databricks" }
$env:DATABRICKS_JSON_BOOTSTRAP = if ($env:DATABRICKS_JSON_BOOTSTRAP) { $env:DATABRICKS_JSON_BOOTSTRAP } else { "false" }
$env:ENABLE_SQLITE_RULE_HISTORY_FALLBACK = if ($env:ENABLE_SQLITE_RULE_HISTORY_FALLBACK) { $env:ENABLE_SQLITE_RULE_HISTORY_FALLBACK } else { "false" }

if (-not $env:FRONTEND_DIST_PATH) {
    $localDist = Join-Path $Root "frontend\dist\index.html"
    if (Test-Path $localDist) {
        $env:FRONTEND_DIST_PATH = Join-Path $Root "frontend\dist"
    }
}

$Port = if ($env:DATABRICKS_APP_PORT) { $env:DATABRICKS_APP_PORT } elseif ($env:PORT) { $env:PORT } else { "8002" }

Set-Location $Backend
python -m uvicorn app.main:app --host 0.0.0.0 --port $Port
