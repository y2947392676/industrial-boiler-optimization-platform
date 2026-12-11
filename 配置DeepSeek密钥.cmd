@echo off
setlocal
chcp 65001 >nul
title DeepSeek API Key Configuration
echo DeepSeek local key configuration
echo.
cd /d "%~dp0"
if errorlevel 1 goto project_error
if not exist "%~dp0.venv\Scripts\python.exe" goto python_missing
if not exist "%~dp0backend\manage.py" goto project_error
if /i "%~1"=="--check" goto check_environment
echo Enter the key in this window only. Input is hidden.
echo.
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0backend\manage.py" configure_deepseek
set "DEEPSEEK_CONFIG_EXIT=%errorlevel%"
if not "%DEEPSEEK_CONFIG_EXIT%"=="0" echo Configuration failed or was cancelled. See the message above.
goto finish
:check_environment
"%~dp0.venv\Scripts\python.exe" -X utf8 -c "import sys, django; print('Python: ' + sys.version.split()[0]); print('Django: ' + django.get_version()); print('Launcher environment OK. No key was requested or read.')"
set "DEEPSEEK_CONFIG_EXIT=%errorlevel%"
goto finish
:python_missing
echo ERROR: The project Python environment is missing.
echo Expected: "%~dp0.venv\Scripts\python.exe"
set "DEEPSEEK_CONFIG_EXIT=1"
goto finish
:project_error
echo ERROR: Cannot find or open the project files beside this launcher.
set "DEEPSEEK_CONFIG_EXIT=1"
:finish
echo.
echo Press any key to close this window.
pause >nul
exit /b %DEEPSEEK_CONFIG_EXIT%
