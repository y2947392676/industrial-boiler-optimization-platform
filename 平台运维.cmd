@echo off
setlocal
cd /d "%~dp0"
rem Single operations entry: menu without arguments, or one of status/start/stop/backup/drill/build/admin.
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\admin\Boiler-Ops.ps1" %*
if errorlevel 1 pause
