param([string]$Python, [switch]$Voice, [switch]$Faces, [switch]$Cpu, [switch]$Git,
      [switch]$Shortcut, [switch]$NonInteractive, [switch]$DryRun)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (![Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Build -lt 10240) {
    throw 'FrameForge requires Windows 10 or 11 x64.'
}
$null=New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot 'logs') -Force
$log=Join-Path $PSScriptRoot ('logs/setup-'+(Get-Date -Format 'yyyy-MM-dd-HHmmss')+'.log')
Start-Transcript -LiteralPath $log | Out-Null
function Choose($Caption) { (Read-Host "$Caption [y/N]") -match '^(y|yes|д|да)$' }
function Invoke-Checked([string]$Exe,[string[]]$Arguments) {
    # Windows PowerShell 5.1 turns any stderr line of a native tool into a
    # terminating error under 'Stop' (pip and winget print warnings there).
    $ErrorActionPreference='Continue'
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw ('Installation step failed: '+$Arguments[0]) }
}
function Find-Python {
    $shellPython=Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
    $candidates=@($Python,
        (Join-Path $PSScriptRoot 'runtimes/python-core/python.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs/Python/Python312/python.exe'),
        (Join-Path $env:ProgramFiles 'Python312/python.exe'),
        (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'), $shellPython)
    # Every Python the official installer registered (user or machine wide),
    # newest first, plus versioned folders: PATH is not refreshed after winget.
    foreach($root in 'HKCU:\Software\Python\PythonCore','HKLM:\Software\Python\PythonCore','HKLM:\Software\WOW6432Node\Python\PythonCore') {
        Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue | Sort-Object PSChildName -Descending | ForEach-Object {
            $installPath=Get-ItemProperty -LiteralPath (Join-Path $_.PSPath 'InstallPath') -ErrorAction SilentlyContinue
            if($installPath.ExecutablePath){$candidates+=$installPath.ExecutablePath}
            elseif($installPath.'(default)'){$candidates+=(Join-Path $installPath.'(default)' 'python.exe')}
        }
    }
    foreach($folder in (Join-Path $env:LOCALAPPDATA 'Programs\Python'),$env:ProgramFiles) {
        Get-ChildItem -LiteralPath $folder -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending | ForEach-Object { $candidates+=(Join-Path $_.FullName 'python.exe') }
    }
    foreach($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate) -and $candidate -notmatch '\\WindowsApps\\') {
            # An old Python fails the assert and prints a traceback; that must
            # only skip the candidate, not abort the whole setup.
            $ErrorActionPreference='Continue'
            try { & $candidate -c 'import sys; assert (3,11) <= sys.version_info[:2] <= (3,13) and sys.maxsize > 2**32' 2>&1 | Out-Null; $ok=($LASTEXITCODE -eq 0) } catch { $ok=$false }
            $ErrorActionPreference='Stop'
            if ($ok) { return $candidate }
        }
    }
}
try {
    if ($PSScriptRoot -match '[&!%]') { Write-Warning 'Characters &, ! or % in the installation path may affect third-party tools.' }
    $winget=Get-Command winget.exe -ErrorAction SilentlyContinue
    $base=Find-Python
    if (!$base -and !$DryRun) {
        if (!$winget) { throw 'Windows App Installer (winget) is needed for automatic Python installation.' }
        # winget exits non-zero when Python 3.12 is already installed and has no
        # newer version; that is fine, the search below decides.
        $ErrorActionPreference='Continue'
        & $winget.Source install --id Python.Python.3.12 -e --source winget --scope user --accept-package-agreements --accept-source-agreements
        $ErrorActionPreference='Stop'
        $base=Find-Python
        if (!$base) { throw 'Python 3.11+ (64-bit) was not found after installation. Close this window and run Setup.cmd again; if it repeats, install Python 3.12 from python.org and tick "Add python.exe to PATH".' }
    }
    if (!$base) { throw 'DryRun needs a test Python path (-Python).' }

    $profileArgs=@('-m','imagegen.components','detect')
    if($Cpu){$profileArgs+='--cpu'}
    $ErrorActionPreference='Continue'; $detected=(& $base @profileArgs 2>$null | ConvertFrom-Json); $ErrorActionPreference='Stop'
    if($LASTEXITCODE -or !$detected){throw 'Hardware probe failed.'}
    Write-Host ('GPU: '+$detected.gpu+' | driver: '+$detected.driver+' | memory: '+$detected.memory_mib+' MiB')
    if($detected.driver_update){Write-Warning ('Update NVIDIA driver to '+$detected.min_driver+' or newer: https://www.nvidia.com/Download/index.aspx')}
    if(!$Cpu -and $detected.export -eq 'cuda' -and !$NonInteractive) {
        $Cpu=Choose 'Use CPU export instead of CUDA/NVENC (slower)?'
    }
    $render=if($Cpu -or $detected.export -eq 'cpu'){'CPU / libx264 (slower)'}else{'CUDA / NVENC'}
    $speech=if($Cpu -or $detected.voice -eq 'cpu'){'CPU / int8'}else{'CUDA'}
    Write-Host "Export: $render | Voice processing: $speech"
    Write-Host 'Base is required (allow 2 GiB on CPU, 4 GiB with CUDA).'
    if(!$NonInteractive){
        if(!$Voice){$Voice=Choose 'Install Voice fitting (up to 5 GiB including the CUDA runtime)?'}
        if(!$Faces){$Faces=Choose 'Install character face checks (allow 1 GiB; InsightFace weights are for non-commercial research)?'}
        if(!$Git -and !(Get-Command git.exe -ErrorAction SilentlyContinue)){$Git=Choose 'Install Git for automatic updates?'}
        if(!$Shortcut){$Shortcut=Choose 'Create a FrameForge desktop shortcut?'}
    }
    $required=if($render -like 'CPU*'){2GB}else{4GB}
    if($Voice){$required+=if($speech -eq 'CUDA'){5GB}else{3GB}}
    if($Faces){$required+=1GB}
    if(!$base -or $Git){$required+=512MB}
    $drive=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($PSScriptRoot))
    if($drive.AvailableFreeSpace -lt $required){throw ('Free space required: '+[Math]::Round($required/1GB,1)+' GiB')}
    Write-Host "Plan: Base, Voice=$Voice, Faces=$Faces, Git=$Git, Shortcut=$Shortcut"
    if($DryRun){Write-Host 'Dry run complete. Installation was not started.'; return}
    if($Git -and !(Get-Command git.exe -ErrorAction SilentlyContinue)){
        if($winget){Invoke-Checked $winget.Source @('install','--id','Git.Git','-e','--source','winget','--accept-package-agreements','--accept-source-agreements')}
        else{Write-Warning 'winget is unavailable. Git is optional: https://git-scm.com/download/win'}
    }
    $appPython=Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if(!(Test-Path -LiteralPath $appPython)){Invoke-Checked $base @('-m','venv','.venv')}
    # Start.cmd starts the program only when this file is there.
    $ready=Join-Path $PSScriptRoot '.venv/frameforge-ready'
    Remove-Item -LiteralPath $ready -ErrorAction SilentlyContinue
    Invoke-Checked $appPython @('-m','pip','install','-r','requirements.txt')
    if($render -like 'CUDA*'){Invoke-Checked $appPython @('-m','pip','install','-r','requirements-gpu.txt')}
    $configure=@('-m','imagegen.components','configure')
    if($Cpu){$configure+='--cpu'}
    Invoke-Checked $appPython $configure
    Invoke-Checked $appPython @('-c', 'import av; from imagegen.server import Application')
    Set-Content -LiteralPath $ready -Value 'ready' -Encoding ascii
    if($Voice){Invoke-Checked $appPython @('-m','imagegen.components','install-voice')}
    if($Faces){Invoke-Checked $appPython @('-m','imagegen.components','install-faces')}
    if($Shortcut){
        $shell=New-Object -ComObject WScript.Shell
        $target=$shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'FrameForge.lnk'))
        $target.TargetPath=Join-Path $PSScriptRoot 'Start.cmd'
        $target.WorkingDirectory=$PSScriptRoot
        $target.Save()
    }
    Write-Host 'Installation complete. Open Start.cmd to configure DeepSeek and Google Flow.'
} finally { Stop-Transcript | Out-Null }
