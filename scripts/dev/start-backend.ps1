<#
.SYNOPSIS
  Start the DQ Demo backend on the port from backend/.env (default 8002).
#>
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$EnvFile = Join-Path $BackendDir ".env"

if (-not (Test-Path $EnvFile)) {
    throw "Not found: $EnvFile — copy backend/.env.example first"
}

$port = "8002"
Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^PORT=(\d+)') { $port = $Matches[1] }
}

Write-Host "[start-backend] Port $port (from backend/.env PORT=)"
Write-Host "[start-backend] After SSO refresh: update keys in backend/.env, then run this script."
Write-Host ""

Set-Location $BackendDir
& (Join-Path $BackendDir ".venv\Scripts\Activate.ps1")
uvicorn app.main:app --reload --port $port
