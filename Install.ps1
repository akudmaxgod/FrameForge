param([string]$Python = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonCandidates = @()
if ($Python) { $pythonCandidates += $Python }
$pythonCandidates += @(
    (Join-Path $PSScriptRoot 'backends\comfy-venv\Scripts\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe')
)
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) { $pythonCandidates += $pythonCommand.Source }
$basePython = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $basePython) { throw 'Python 3.11+ was not found.' }
& $basePython -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11+ required'"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ required.' }
& $basePython -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Cannot create virtual environment.' }
$runtimePython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $runtimePython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check network access; no successful installation is assumed.' }
& $runtimePython -m imagegen.verify
if ($LASTEXITCODE -ne 0) { throw 'Bundled inference file verification failed.' }
& $runtimePython tests\run_v3_test_system.py hard
if ($LASTEXITCODE -ne 0) { throw 'Critical hard tests failed. Read the error before running the application.' }
Write-Host 'Application dependencies installed and critical hard tests passed. Run Test-Full.ps1 only for a release-wide regression.'
