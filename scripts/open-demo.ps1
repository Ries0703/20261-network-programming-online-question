param(
    [string]$ServerHost = "anhdung0401.id.vn",
    [int]$Port = 5051,
    [string]$PythonPath = "",
    [switch]$CheckOnly
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = "Stop"
if ($Port -lt 1 -or $Port -gt 65535) { throw "Invalid TCP port." }
if ($ServerHost -notmatch '^[a-zA-Z0-9.:-]+$') { throw "Enter a hostname or IP address." }

$clientPath = Join-Path $projectRoot 'client\app.py'
if (-not (Test-Path -LiteralPath $clientPath -PathType Leaf)) { throw "Client not found: $clientPath" }

$candidates = @()
if ($PythonPath) { $candidates += $PythonPath }
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    $found = & $pyLauncher.Source -3 -c 'import sys; print(sys.executable)' 2>$null
    if ($LASTEXITCODE -eq 0) { $candidates += $found }
}
$candidates += @(Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe" -ErrorAction SilentlyContinue | ForEach-Object FullName)
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) { $candidates += $pythonCommand.Source }
$selectedPython = $null
foreach ($candidate in ($candidates | Select-Object -Unique)) {
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
    & $candidate -c 'import tkinter, socket, json' 2>$null
    if ($LASTEXITCODE -eq 0) { $selectedPython = $candidate; break }
}
if (-not $selectedPython) { throw "Python 3 with Tcl/Tk not found. Install Python or pass -PythonPath C:\path\python.exe." }

$helpText = & $selectedPython $clientPath --help 2>&1
if ($LASTEXITCODE -ne 0 -or ($helpText -join "`n") -notmatch '--username') {
    throw "This launcher needs the updated client with --username support. Update the project files first."
}
if ($CheckOnly) {
    Write-Host "Ready: Python/Tk and the four-window launcher are available. No connection or sign-in was attempted."
    exit 0
}

$accounts = @('admin', 'teacher', 'student1', 'student2')
$windowedPython = Join-Path (Split-Path -Parent $selectedPython) 'pythonw.exe'
$launcher = if (Test-Path -LiteralPath $windowedPython -PathType Leaf) { $windowedPython } else { $selectedPython }
foreach ($account in $accounts) {
    $arguments = '"{0}" --host "{1}" --port {2} --username "{3}" --window-title "Online Testing - {3}"' -f $clientPath, $ServerHost, $Port, $account
    $process = Start-Process -FilePath $launcher -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Normal -PassThru
    Write-Host ("Opened {0} (PID {1})" -f $account, $process.Id)
}

$demoLabel = 'CP2-' + (Get-Date -Format 'MMdd-HHmmss')
Write-Host ""
Write-Host "Four independent clients: $ServerHost`:$Port (direct TCP)."
Write-Host "Sign in with the password of each account. This script does not store or send passwords."
Write-Host "Use a fresh name for this run: $demoLabel"
Write-Host "Guide: $(Join-Path $projectRoot 'docs\final\DEMO.md')"
