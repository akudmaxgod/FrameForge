param([string]$Python = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$runtimePython = $Python
if (-not $runtimePython) { $runtimePython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $runtimePython)) { throw 'Python environment not found. Run Install.ps1 first.' }

& $runtimePython tests\run_v3_test_system.py hard
if ($LASTEXITCODE -ne 0) { throw 'Critical Python tests failed.' }

$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) { throw 'Node.js is required for the critical browser smoke test.' }
& $node.Source --test tests\ui.spec.mjs
if ($LASTEXITCODE -ne 0) { throw 'Critical browser tests failed.' }

Write-Host 'Hard gate passed: Forgotten Cities, animation protection, critical V3 contracts and browser UI.'
