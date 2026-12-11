@echo off
setlocal
cd /d "%~dp0"
if not exist tmp mkdir tmp
set "LOG=tmp\claude-frontend-build.log"
rem Codex bundles its own Node; add it (and common Node locations) to PATH for this window only.
set "CR=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies"
set "PATH=%CR%\node\bin;%CR%\node;%CR%\bin\override;%CR%\bin\fallback;%CR%\bin;%ProgramFiles%\nodejs;%APPDATA%\npm;%LOCALAPPDATA%\pnpm;%PATH%"
echo.
echo  Building the frontend (type check + vite build). This takes about 1 minute...
echo.
echo [node] > "%LOG%"
where node >> "%LOG%" 2>&1
if errorlevel 1 (
  echo Node.js was not found. >> "%LOG%"
  set RESULT=9009
  goto done
)
cd frontend
node node_modules\typescript\bin\tsc --noEmit -p tsconfig.contracts.json >> "..\%LOG%" 2>&1
if errorlevel 1 ( set RESULT=1 & cd .. & goto done )
node node_modules\vue-tsc\bin\vue-tsc.js --noEmit >> "..\%LOG%" 2>&1
if errorlevel 1 ( set RESULT=2 & cd .. & goto done )
node node_modules\vite\bin\vite.js build >> "..\%LOG%" 2>&1
if errorlevel 1 ( set RESULT=3 & cd .. & goto done )
set RESULT=0
cd ..
:done
echo exit=%RESULT%>> "%LOG%"
echo.
if "%RESULT%"=="0" (
  echo  BUILD OK. Refresh the platform page with Ctrl+F5.
) else (
  echo  BUILD FAILED. Log: %LOG%
  echo.
  type "%LOG%"
)
echo.
pause
