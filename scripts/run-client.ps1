param(
    [string]$ServerHost = "anhdung0401.id.vn",
    [int]$Port = 5051,
    [string]$PythonPath = ""
)
$projectRoot = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = "Stop"
if ($Port -lt 1 -or $Port -gt 65535) { throw "Invalid TCP port" }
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
if (-not $selectedPython) { throw "Python3 with Tcl/Tk not found. Install Python or pass -PythonPath C:\path\python.exe." }
Push-Location -LiteralPath $projectRoot
try {
    & $selectedPython client/app.py --host $ServerHost --port $Port
    if ($LASTEXITCODE -ne 0) { throw "Client exited with code $LASTEXITCODE" }
} finally { Pop-Location }
