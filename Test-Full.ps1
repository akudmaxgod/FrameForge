param([string]$Python = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$runtimePython = $Python
if (-not $runtimePython) { $runtimePython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $runtimePython)) { throw 'Python environment not found. Run Install.ps1 first.' }

& $runtimePython tests\run_v3_test_system.py full
if ($LASTEXITCODE -ne 0) { throw 'Full release regression failed.' }

Write-Host 'Full release regression passed.'
