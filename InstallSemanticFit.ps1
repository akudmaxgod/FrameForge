$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
& .\.venv\Scripts\python.exe -m imagegen.components install-voice
exit $LASTEXITCODE
