@echo off
setlocal
cd /d "%~dp0"
if not exist tmp mkdir tmp
rem A fresh log per run: the started supervisor inherits the log handle and keeps it open.
set "LOG=tmp\claude-restart-%RANDOM%%RANDOM%.log"
echo Restarting STEAMLAB (stop, then start)...
echo [stop] > "%LOG%"
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Stop-Demo.ps1" >> "%LOG%" 2>&1
echo stop_exit=%errorlevel%>> "%LOG%"
rem Fallback: if port 8000 still listens, use the supervisor's own stop file and wait for the port to close.
powershell -NoProfile -ExecutionPolicy RemoteSigned -Command "$r='%~dp0tmp\run'; if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { [IO.File]::WriteAllText($r+'\stop.request','stop'); Write-Output '[fallback] stop.request written'; for ($i=0; $i -lt 80; $i++) { Start-Sleep -Milliseconds 500; if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) { Write-Output '[fallback] port 8000 closed'; break } } }" >> "%LOG%" 2>&1
echo [start] >> "%LOG%"
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Start-Demo.ps1" -NoBrowser >> "%LOG%" 2>&1
echo start_exit=%errorlevel%>> "%LOG%"
copy /y "%LOG%" tmp\claude-restart-latest.log >nul 2>&1
type "%LOG%"
echo.
echo Done. You can close this window.
timeout /t 15
