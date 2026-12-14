param([int]$Port = 8765, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonCandidates = @(
    (Join-Path $PSScriptRoot '.venv\Scripts\python.exe'),
    (Join-Path $PSScriptRoot 'backends\comfy-venv\Scripts\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe')
)
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) { $pythonCandidates += $pythonCommand.Source }
$runtimePython = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $runtimePython) { throw 'Python 3.11+ was not found. Install Python, then run Install.ps1.' }
$taskLaunchArguments = @('-m', 'imagegen.launch', '--data', (Join-Path $PSScriptRoot 'data'), '--port', $Port)
if (-not $NoBrowser) { $taskLaunchArguments += '--open' }
& $runtimePython @taskLaunchArguments
if ($LASTEXITCODE -ne 10) { exit $LASTEXITCODE }
& $runtimePython -c "import sys; assert sys.version_info >= (3,11); import PIL; import insightface; import onnxruntime"
if ($LASTEXITCODE -ne 0) { throw 'Python, Pillow, InsightFace or ONNX Runtime is missing. Run Install.ps1 first.' }
& $runtimePython -m imagegen.verify --quick
if ($LASTEXITCODE -ne 0) { throw 'Bundled inference files are missing or changed. See MODEL_MANIFEST.json.' }
if ($NoBrowser) { & $runtimePython -m imagegen --port $Port }
else { & $runtimePython -m imagegen --port $Port --open }
exit $LASTEXITCODE
