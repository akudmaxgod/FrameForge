$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

& 'backends/comfy-venv/Scripts/python.exe' -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (-not (Test-Path 'node_modules/playwright-core')) {
    pnpm install --ignore-scripts
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
pnpm test:ui
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
