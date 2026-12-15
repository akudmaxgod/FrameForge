param([int]$Port=8765,[switch]$NoBrowser)
Set-Location -LiteralPath $PSScriptRoot
$python=Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if(!(Test-Path -LiteralPath $python)){throw 'Run Setup.cmd first.'}
$argsForApp=@('-m','imagegen','--port',$Port)
if(!$NoBrowser){$argsForApp+='--open'}
& $python @argsForApp
exit $LASTEXITCODE
