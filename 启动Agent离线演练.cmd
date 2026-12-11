@echo off
setlocal
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0scripts\verify_agent.py" --preview --seconds 14400
if errorlevel 1 pause
endlocal
