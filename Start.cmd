@echo off
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "READY=%~dp0.venv\frameforge-ready"
rem Python alone is not enough: an interrupted setup leaves it without the libraries.
if exist "%PY%" if not exist "%READY%" "%PY%" -c "import av; from imagegen.server import Application" >nul 2>nul && echo ready>"%READY%"
if not exist "%READY%" (
  echo Mirage is not installed yet or its setup was interrupted. Starting setup...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup.ps1"
)
if not exist "%READY%" (
  echo.
  echo Setup did not finish. Send a screenshot of this window and the newest file from the logs folder.
  pause
  exit /b 1
)
"%PY%" -m imagegen --data "%~dp0data" --port 8765 --open
if errorlevel 1 pause
