param([string]$Version, [string]$Notes, [switch]$DryRun, [switch]$RunTests)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { $python = 'python' }
$arguments = @('-m', 'imagegen.publish')
if ($Version) { $arguments += @('--version', $Version) }
if ($Notes) { $arguments += @('--notes', $Notes) }
if ($DryRun) { $arguments += '--dry-run' }
if ($RunTests) { $arguments += '--run-tests' }
& $python @arguments
exit $LASTEXITCODE
