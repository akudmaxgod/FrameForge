@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo FrameForge is not installed yet. Starting setup...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup.ps1"
  if not exist "%~dp0.venv\Scripts\python.exe" (
    echo.
    echo Setup did not finish. Send a screenshot of this window and the newest file from the logs folder.
    pause
    exit /b 1
  )
)
"%~dp0.venv\Scripts\python.exe" -m imagegen --data "%~dp0data" --port 8765 --open
if errorlevel 1 pause
