param([int]$Port = 8765, [int[]]$HelperPorts = @(8188, 11435))

$ErrorActionPreference = 'Stop'

function Get-Listener([int]$LocalPort) {
    Get-NetTCPConnection -LocalPort $LocalPort -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique |
        ForEach-Object { Get-CimInstance Win32_Process -Filter "ProcessId=$_" -ErrorAction SilentlyContinue }
}

# Another program may use the same port: only processes started from this folder are stopped.
function Test-Own($Process) {
    $folder = $PSScriptRoot.TrimEnd('\') + '\'
    foreach ($text in $Process.ExecutablePath, $Process.CommandLine) {
        if ($text -and $text.Replace('/', '\').IndexOf($folder, [StringComparison]::OrdinalIgnoreCase) -ge 0) { return $true }
    }
    return $false
}

$stopped = $false
foreach ($process in @(Get-Listener $Port)) {
    if (!(Test-Own $process) -or $process.CommandLine -notmatch 'imagegen') {
        Write-Host "Порт $Port занят другой программой ($($process.Name)). Она не остановлена."
        continue
    }
    # Ask politely first: a killed program treats its unfinished work as a crash.
    try {
        $address = "http://127.0.0.1:$Port"
        $token = (Invoke-RestMethod -Uri "$address/api/session" -TimeoutSec 5).token
        $null = Invoke-RestMethod -Method Post -Uri "$address/api/shutdown" -Headers @{ 'X-Session-Token' = $token } -TimeoutSec 5
        Wait-Process -Id $process.ProcessId -Timeout 30 -ErrorAction SilentlyContinue
    } catch {
        Write-Host 'Mirage не отвечает, закрываю принудительно.'
    }
    if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
    }
    $stopped = $true
}

foreach ($helperPort in $HelperPorts) {
    foreach ($process in @(Get-Listener $helperPort)) {
        if (Test-Own $process) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
    }
}

if ($stopped) { Write-Host 'Mirage остановлен.' } else { Write-Host 'Mirage не запущен.' }
