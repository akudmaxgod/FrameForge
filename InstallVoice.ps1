$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$runtime = Join-Path $PSScriptRoot 'backends\voice-venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) {
    & .\.venv\Scripts\python.exe -m venv backends\voice-venv
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать среду распознавания речи.' }
}
& $runtime -m pip install -r requirements-voice.txt
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить распознавание речи.' }
& $runtime -c "from huggingface_hub import snapshot_download; snapshot_download('mobiuslabsgmbh/faster-whisper-large-v3-turbo', local_dir='models/voice/turbo')"
if ($LASTEXITCODE -ne 0) { throw 'Не удалось загрузить модель распознавания речи.' }
Write-Output 'Распознавание речи готово. Перезапустите FrameForge.'
