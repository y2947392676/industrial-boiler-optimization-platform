<#
锅炉平台：每日数据库备份（由计划任务调用，也可手动运行）。

MySQL84 没在运行、或 20 小时内已有备份时跳过；否则执行一次 backup_database（在线逻辑备份，
写到 backups\，带校验清单）。不删除任何旧备份。结果追加到 tmp\run\nightly-backup.log。
-DryRun：只做检查并说明会不会备份，不执行备份。
#>
param(
    [int]$MinHoursBetween = 20,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$runDir = Join-Path $projectRoot 'tmp\run'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$log = Join-Path $runDir 'nightly-backup.log'

function Write-Log([string]$message) {
    $line = '{0} {1}{2}' -f (Get-Date -Format s), $(if ($DryRun) { '[dry-run] ' } else { '' }), $message
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    Write-Host $line
}

try {
    $service = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
    if (-not $service -or $service.Status -ne 'Running') {
        Write-Log 'skipped: MySQL84 is not running'
        exit 0
    }
    $latest = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'backups') -Filter 'boiler-mysql-*.manifest.json' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latest -and ((Get-Date) - $latest.LastWriteTime).TotalHours -lt $MinHoursBetween) {
        Write-Log ('skipped: recent backup ' + $latest.Name)
        exit 0
    }
    if ($DryRun) {
        Write-Log ('would run backup_database; latest backup ' + $(if ($latest) { $latest.Name } else { 'none' }))
        exit 0
    }
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
    $manage = Join-Path $projectRoot 'backend\manage.py'
    $process = Start-Process -FilePath $python -ArgumentList @('-X', 'utf8', ('"{0}"' -f $manage), 'backup_database') `
        -WorkingDirectory $projectRoot -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput (Join-Path $runDir 'nightly-backup.stdout.txt') -RedirectStandardError (Join-Path $runDir 'nightly-backup.stderr.txt')
    Write-Log ('backup_database exit=' + $process.ExitCode)
    exit $process.ExitCode
} catch {
    Write-Log ('failed: ' + $_.Exception.Message)
    exit 1
}
