param([string]$Python='')
$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'Setup.ps1') -Python $Python -NonInteractive
