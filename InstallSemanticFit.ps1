$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$runtimePython = Join-Path $PSScriptRoot 'backends/voice-venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $runtimePython)) { throw 'Run InstallVoice.ps1 first to install local speech recognition.' }
& $runtimePython -m pip install -r requirements-semantic.txt
if ($LASTEXITCODE -ne 0) { throw 'Semantic runtime installation failed.' }
& $runtimePython scripts/install_semantic_model.py
if ($LASTEXITCODE -ne 0) { throw 'Semantic model download/verification failed.' }
Write-Host 'Local semantic fitting is ready. Restart FrameForge. No audio/text was sent to an inference API.'
