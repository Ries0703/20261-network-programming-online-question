$projectRoot = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $projectRoot
try {
    docker compose stop server
    if ($LASTEXITCODE -ne 0) { throw "Could not stop the server; reset cancelled." }
    docker compose run --rm --no-deps server python3 tools/reset_demo.py
    if ($LASTEXITCODE -ne 0) { throw "Backup/reset failed. The server remains stopped; inspect the error before retrying." }
    docker compose up -d server
    if ($LASTEXITCODE -ne 0) { throw "Reset completed but server restart failed." }
    Write-Host "Local development database archived if present. The restarted server has an empty schema."
    Write-Host "Use tools/generate_demo_data.py with the development server stopped before signing in."
} finally { Pop-Location }
