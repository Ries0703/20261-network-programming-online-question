$projectRoot = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = 'Stop'
$compose = @('compose', '-p', 'online-testing-lan', '-f', (Join-Path $projectRoot 'deployment\lan.yml'))
$privateDir = Join-Path $projectRoot 'build\lan'
$passwordFile = Join-Path $privateDir 'password.txt'
New-Item -ItemType Directory -Force -Path $privateDir | Out-Null
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls.exe $privateDir /inheritance:r /grant:r "*${sid}:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE) { throw 'Cannot restrict access to the LAN password directory.' }

# Only the one-off initialization container can access the private directory.
@"
import os, secrets, sqlite3, subprocess
from pathlib import Path

path = Path(os.environ['APP_DATA_DIR']) / 'testing-app.sqlite3'
password = Path('/private/password.txt')
with sqlite3.connect(path) as db:
    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    occupied = any(db.execute('SELECT 1 FROM "' + name.replace('"', '""') + '" LIMIT 1').fetchone()
                   for name, in tables)
db.close()
if occupied:
    print('Keeping existing LAN database.')
else:
    if not password.exists():
        with password.open('x', encoding='ascii') as f:
            f.write(secrets.token_urlsafe(18))
    os.environ['LAN_PASSWORD'] = password.read_text(encoding='ascii').strip()
    subprocess.run(['python3', 'tools/generate_demo_data.py', '--fixtures-only',
                    '--questions', '90', '--students', '12', '--teachers', '2',
                    '--password-env', 'LAN_PASSWORD'], check=True)
"@ | docker @compose run --rm -T --no-deps -v "${privateDir}:/private" server python3 -
if ($LASTEXITCODE) { throw 'LAN database initialization failed.' }

docker @compose up -d --force-recreate --wait --wait-timeout 90 server
if ($LASTEXITCODE) { throw 'LAN server failed its readiness check.' }
$indices = (Get-NetAdapter -Physical | Where-Object Status -eq 'Up').ifIndex
Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.InterfaceIndex -in $indices -and $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*'
} | ForEach-Object { Write-Host "LAN ($($_.InterfaceAlias))  $($_.IPAddress):5051" }
if (Test-Path -LiteralPath $passwordFile) {
    Write-Host "Initial demo password file  $passwordFile"
} else {
    Write-Warning 'Existing database preserved. Original password file is unavailable.'
}
