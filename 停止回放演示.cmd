@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" "%~dp0backend\replay\demo_launcher.py" stop %*
set "REPLAY_EXIT=%errorlevel%"
if not "%REPLAY_EXIT%"=="0" (
  echo 停止未完成。请查看 tmp\replay-demo-console\ 中的日志。
  if "%~1"=="" pause
)
exit /b %REPLAY_EXIT%
