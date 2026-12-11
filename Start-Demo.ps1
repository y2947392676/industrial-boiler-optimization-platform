param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'

function Test-PlatformReady($Health) {
    return $null -ne $Health -and $Health.application -eq 'boiler-intelligence' -and
        $Health.status -eq 'ready' -and $Health.web.status -eq 'ready' -and
        $Health.database.status -eq 'ready' -and $Health.worker.status -in @('ready', 'running', 'healthy', 'idle') -and $Health.alerts.status -eq 'ready' -and $Health.trainer.status -in @('ready','running')
}

$projectRoot = $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$stateDir = Join-Path $projectRoot 'tmp\run'
$baseUrl = 'http://127.0.0.1:8000'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Project Python environment is missing. See README.md for setup.' }
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\dist\index.html'))) { throw 'Frontend build is missing. Build frontend first; see README.md.' }
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
$alreadyRunning = $false
$ready = $false
$lastHealth = $null
$startedProcess = $null
try {
    $reply = Invoke-RestMethod -Uri "$baseUrl/api/ops/health/" -TimeoutSec 3
    if ($reply.application -eq 'boiler-intelligence') {
        $alreadyRunning = $true
        $lastHealth = $reply
        $ready = Test-PlatformReady $reply
    }
    else { throw 'Port 8000 is serving another application.' }
} catch {
    if ($_.Exception.Message -like '*another application*') { throw }
}
if (-not $alreadyRunning) {
    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if ($listener) { throw 'Port 8000 is already in use. No existing process was stopped.' }
    # No replacement of a running service. Pending migrations are applied only after a verified backup (below).
    # call_command preserves database/configuration exceptions separately from
    # migrate --check's SystemExit(1), which specifically means pending migrations.
    $migrationCheck = @'
import os, sys
sys.path.insert(0, sys.argv[1])
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
try:
    import django
    from django.core.management import call_command
    from django.db import DatabaseError
except Exception as exc:
    print('Django initialization failed (' + type(exc).__name__ + ').', file=sys.stderr)
    sys.exit(4)
try:
    django.setup()
    call_command('migrate', check_unapplied=True, interactive=False, verbosity=0)
except DatabaseError as exc:
    print('Database check failed (' + type(exc).__name__ + ').', file=sys.stderr)
    sys.exit(3)
except Exception as exc:
    print('Migration check failed (' + type(exc).__name__ + ').', file=sys.stderr)
    sys.exit(4)
'@
    & $pythonExe -c $migrationCheck (Join-Path $projectRoot 'backend') | Out-Null
    $migrationExit = $LASTEXITCODE
    if ($migrationExit -eq 1) {
        # Since 2026-11-24 (user decision) the start button upgrades the database itself: a verified backup is
        # written first, and only after it succeeds are the pending migrations applied. No service is running yet.
        try {
            $notice = New-Object -ComObject WScript.Shell
            $null = $notice.Popup("平台有数据库升级要做：先自动备份数据库，再升级，然后启动。`n备份可能需要几分钟，请稍候，不要关机。", 6, '工业锅炉智能优化平台', 64)
        } catch { }
        $upgradeLog = Join-Path $stateDir 'upgrade-last.log'
        $upgrade = Start-Process -FilePath $pythonExe -ArgumentList @('-X', 'utf8', 'manage.py', 'upgrade_database') -WorkingDirectory (Join-Path $projectRoot 'backend') -WindowStyle Hidden -PassThru -RedirectStandardOutput ($upgradeLog + '.stdout') -RedirectStandardError $upgradeLog
        $null = $upgrade.Handle
        $upgrade.WaitForExit()
        if ($upgrade.ExitCode -eq 2) { throw "数据库需要升级，但自动备份没有成功，所以没有升级、平台没有启动。请查看 $upgradeLog（常见原因：磁盘空间不足、MySQL 工具不可用）。" }
        if ($upgrade.ExitCode -ne 0) { throw "数据库已备份，但升级没有完成，平台没有启动。备份文件名和原因见 $upgradeLog；请联系管理员，必要时用该备份恢复。" }
        # Confirm the upgrade with the same check before any service starts.
        & $pythonExe -c $migrationCheck (Join-Path $projectRoot 'backend') | Out-Null
        $migrationExit = $LASTEXITCODE
        if ($migrationExit -eq 1) { throw "数据库升级后仍有未完成的升级项，平台没有启动。详情见 $upgradeLog。" }
    }
    if ($migrationExit -eq 3) { throw 'Database connection/query check failed. Check the MySQL service, connection settings and error log. Pending migrations could not be determined; no migration was applied.' }
    if ($migrationExit -ne 0) { throw 'Database migration check could not complete. Inspect the error above and Django configuration. No migration was applied.' }
    $process = Start-Process -FilePath $pythonExe -ArgumentList @('-m','operations.supervisor') -WorkingDirectory (Join-Path $projectRoot 'backend') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $stateDir 'supervisor.stdout.log') -RedirectStandardError (Join-Path $stateDir 'supervisor.stderr.log')
    $startedProcess = $process
    @{ process_id = $process.Id; executable = $pythonExe; project = $projectRoot; url = $baseUrl; kind = 'supervisor'; created_at = $process.StartTime.ToUniversalTime().ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stateDir 'server.json') -Encoding UTF8
}
# Existing and newly started services must satisfy the same overall condition.
# A running HTTP process alone does not establish calculation availability.
for ($attempt = 0; -not $ready -and $attempt -lt 60; $attempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $lastHealth = Invoke-RestMethod -Uri "$baseUrl/api/ops/health/" -TimeoutSec 2
        $ready = Test-PlatformReady $lastHealth
    } catch { $lastHealth = $null }
    if ($null -ne $startedProcess -and $startedProcess.HasExited) { break }
}
if (-not $ready) {
    if ($null -ne $lastHealth -and $lastHealth.application -eq 'boiler-intelligence') {
        throw "STEAMLAB is degraded: web=$($lastHealth.web.status), database=$($lastHealth.database.status), worker=$($lastHealth.worker.status), alerts=$($lastHealth.alerts.status), trainer=$($lastHealth.trainer.status). Inspect Service status at $baseUrl and logs in $stateDir. No existing service was replaced."
    }
    throw "STEAMLAB is unavailable: overall readiness could not be confirmed. Inspect $stateDir\supervisor.stderr.log and service logs."
}
Write-Host "STEAMLAB is ready: $baseUrl" -ForegroundColor Cyan
Write-Host 'Public datasets and trained models are local. Internet is not required for the demonstration.'
if (-not $NoBrowser) { Start-Process $baseUrl }
