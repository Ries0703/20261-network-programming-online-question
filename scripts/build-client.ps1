param([string]$PythonPath = '')
$projectRoot = Split-Path -Parent $PSScriptRoot
$ErrorActionPreference = 'Stop'
$toolVersion = '6.22.3'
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
$basePython = $null
foreach ($candidate in ($candidates | Select-Object -Unique)) {
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
    & $candidate -c 'import tkinter,struct; assert struct.calcsize("P")==8' 2>$null
    if ($LASTEXITCODE -eq 0) { $basePython = $candidate; break }
}
if (-not $basePython) { throw 'Build requires Windows x64 Python3 with Tcl/Tk. Pass -PythonPath if needed.' }
if ($env:OS -ne 'Windows_NT') { throw 'Build this Windows executable on Windows.' }

$buildRoot = Join-Path $projectRoot 'build\windows-client'
$venvPath = Join-Path $buildRoot '.venv'
$buildPython = Join-Path $venvPath 'Scripts\python.exe'
$distPath = Join-Path $projectRoot 'dist'
New-Item -ItemType Directory -Path $buildRoot, $distPath -Force | Out-Null
if (-not (Test-Path -LiteralPath $buildPython)) {
    & $basePython -m venv $venvPath
    if ($LASTEXITCODE -ne 0) { throw 'Could not create isolated packaging environment.' }
}
$installedVersion = & $buildPython -c 'import importlib.metadata; print(importlib.metadata.version("pyinstaller"))' 2>$null
if ($LASTEXITCODE -ne 0 -or $installedVersion -ne $toolVersion) {
    & $buildPython -m pip install --disable-pip-version-check "pyinstaller==$toolVersion"
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the pinned packaging tool.' }
}
$oldCache = $env:PYINSTALLER_CONFIG_DIR
$oldTcl = $env:TCL_LIBRARY
$oldTk = $env:TK_LIBRARY
$env:PYINSTALLER_CONFIG_DIR = Join-Path $buildRoot 'cache'
Push-Location -LiteralPath $projectRoot
try {
    # Python 3.13.0 venv on Windows may not discover base Tcl/Tk data by itself.
    $tkPaths = @(& $basePython -c 'import sys,pathlib,tkinter; p=pathlib.Path(sys.base_prefix)/"tcl"; print(p/("tcl"+str(tkinter.TclVersion))); print(p/("tk"+str(tkinter.TkVersion)))')
    if ($LASTEXITCODE -ne 0 -or $tkPaths.Count -ne 2) { throw 'Could not locate base Python Tcl/Tk.' }
    if (-not (Test-Path -LiteralPath (Join-Path $tkPaths[0] 'init.tcl')) -or
        -not (Test-Path -LiteralPath (Join-Path $tkPaths[1] 'tk.tcl'))) { throw 'Base Python Tcl/Tk data is missing.' }
    $env:TCL_LIBRARY = $tkPaths[0]
    $env:TK_LIBRARY = $tkPaths[1]
    & $buildPython -c 'import tkinter,struct; assert struct.calcsize("P")==8; r=tkinter.Tk(); r.withdraw(); r.update_idletasks(); r.destroy(); print("Isolated packaging Python/Tk ready.")'
    if ($LASTEXITCODE -ne 0) { throw 'Packaging Python must be x64 and have working Tcl/Tk.' }
    # Package only the GUI entry point and its imports. No server/data/secrets.
    & $buildPython -m PyInstaller --noconfirm --clean --onefile --windowed --noupx `
        --name OnlineTestingClient --distpath $distPath `
        --workpath (Join-Path $buildRoot 'pyinstaller') --specpath $buildRoot `
        --paths $projectRoot (Join-Path $projectRoot 'client\app.py')
    if ($LASTEXITCODE -ne 0) { throw 'Windows client build failed.' }
    $exe = Join-Path $distPath 'OnlineTestingClient.exe'
    $smoke = Start-Process -FilePath $exe -ArgumentList '--smoke' -WindowStyle Hidden -PassThru
    if (-not $smoke.WaitForExit(30000)) {
        $smoke.Kill()
        throw 'Packaged Tk smoke check timed out.'
    }
    if ($smoke.ExitCode -ne 0) { throw "Packaged Tk smoke check failed: $($smoke.ExitCode)" }

    $stage = Join-Path $buildRoot ('package-' + [guid]::NewGuid().ToString('N'))
    $package = Join-Path $stage 'OnlineTestingClient'
    New-Item -ItemType Directory -Path $package -Force | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $package 'OnlineTestingClient.exe')
    $guide = @'
ONLINE TESTING CLIENT - WINDOWS x64

1. Extract this ZIP into a folder.
2. Double-click OnlineTestingClient.exe.
3. Set Server host to the LAN address supplied by the host. Port 5051. Click Connect / reconnect.
4. Sign in using the account/password assigned by Dung.

No Python, compiler, Docker or WSL installation is needed on this client machine.
Use the same LAN or hotspot as the server. 127.0.0.1 only works on the server PC.
Host and port can be changed in the GUI.

To open a second client, double-click the EXE again. Use a different account:
a new login replaces that account's previous editing session.

Optional: Open-4-Clients.cmd opens admin, teacher, student1 and student2 windows.
It only prefills usernames; passwords must be entered in each window.
No passwords, question bank, database or server are included in this package.

ROOM QUICK CHECK
- Start with a new WAITING room. Duration is in SECONDS:120 means two minutes.
- All participants Join before the owner starts the room.
- After Start, each joined Student receives an independent attempt.
- Wait for server-confirmed save before submitting.
- Early submitters wait for room FINISHED before viewing their score/feedback.
- If disconnected, reconnect and reload before retrying an unconfirmed action.

This build targets Windows 10/11 x64.

'@
    [IO.File]::WriteAllText((Join-Path $package 'README.txt'), $guide, [Text.UTF8Encoding]::new($false))
    $launcher = @'
@echo off
setlocal
start "" "%~dp0OnlineTestingClient.exe" --username admin --window-title "Online Testing - admin"
start "" "%~dp0OnlineTestingClient.exe" --username teacher --window-title "Online Testing - teacher"
start "" "%~dp0OnlineTestingClient.exe" --username student1 --window-title "Online Testing - student1"
start "" "%~dp0OnlineTestingClient.exe" --username student2 --window-title "Online Testing - student2"
endlocal
'@
    [IO.File]::WriteAllText((Join-Path $package 'Open-4-Clients.cmd'), ($launcher -replace "`r?`n", "`r`n"), [Text.ASCIIEncoding]::new())
    $zip = Join-Path $distPath 'OnlineTestingClient-Windows-x64.zip'
    Compress-Archive -LiteralPath $package -DestinationPath $zip -Force
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    [IO.File]::WriteAllText((Join-Path $distPath 'OnlineTestingClient.sha256.txt'), "$hash  OnlineTestingClient.exe`n", [Text.ASCIIEncoding]::new())
    Write-Host "Executable: $exe"
    Write-Host "Share ZIP: $zip"
    Write-Host "SHA256: $hash"
} finally {
    Pop-Location
    if ($null -eq $oldCache) { Remove-Item Env:\PYINSTALLER_CONFIG_DIR -ErrorAction SilentlyContinue }
    else { $env:PYINSTALLER_CONFIG_DIR = $oldCache }
    if ($null -eq $oldTcl) { Remove-Item Env:\TCL_LIBRARY -ErrorAction SilentlyContinue }
    else { $env:TCL_LIBRARY = $oldTcl }
    if ($null -eq $oldTk) { Remove-Item Env:\TK_LIBRARY -ErrorAction SilentlyContinue }
    else { $env:TK_LIBRARY = $oldTk }
}
