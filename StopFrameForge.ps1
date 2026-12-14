param()

$ErrorActionPreference = 'Stop'
$ports = 8765, 8188, 11435
$pids = @()

foreach ($port in $ports) {
    $pids += @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

foreach ($processId in ($pids | Sort-Object -Unique)) {
    Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
}

Write-Host 'FrameForge, ComfyUI и локальный анализатор остановлены.'
