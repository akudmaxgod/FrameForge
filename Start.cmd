@echo off
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m imagegen --data "%~dp0data" --port 8765 --open
if errorlevel 1 pause
