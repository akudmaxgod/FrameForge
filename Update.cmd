@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m imagegen.updates
) else (
  python -m imagegen.updates
)
exit /b %errorlevel%
