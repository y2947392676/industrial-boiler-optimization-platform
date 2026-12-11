param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Start', 'Stop')]
    [string]$Action,
    [switch]$NoBrowser,
    [switch]$Quiet
)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$stateDir = Join-Path $projectRoot 'tmp\run'
$label = if ($Action -eq 'Start') { '启动' } else { '关闭' }

function Test-LocalMySql {
    # Only manage this installation's local MySQL service. Keep SQLite and
    # explicitly configured remote databases under their existing management.
    if ($env:BOILER_DATABASE_PATH) { return $false }
    $configPath = if ($env:BOILER_DB_CONFIG) { $env:BOILER_DB_CONFIG } else { Join-Path $projectRoot '.local\database.json' }
    if (-not (Test-Path -LiteralPath $configPath)) { return $false }
    $config = [IO.File]::ReadAllText($configPath) | ConvertFrom-Json
    if ($config.engine -ne 'mysql' -or $config.host -notin @('127.0.0.1', 'localhost', '::1')) { return $false }
    if ($config.port -and [int]$config.port -ne 3306) { return $false }
    return $true
}

function Stop-DesktopDatabase {
    # Stop MySQL cleanly after the platform, so shutting the computer down afterwards cannot kill it
    # mid-write (Windows gives services only a few seconds at shutdown; see docs/research/2026-10-29/mysql-crash/).
    if (-not (Test-LocalMySql)) { return }
    $service = Get-Service -Name 'MySQL84' -ErrorAction Stop
    if ($service.Status -eq 'Stopped') { return }
    try {
        Stop-Service -Name 'MySQL84' -ErrorAction Stop
    } catch {
        # Same consent pattern as starting: elevate only for stopping the fixed database service.
        $adminCommand = '$ErrorActionPreference = ''Stop''; try { Stop-Service -Name ''MySQL84''; (Get-Service -Name ''MySQL84'').WaitForStatus(''Stopped'', [TimeSpan]::FromSeconds(90)); exit 0 } catch { exit 1 }'
        $encodedCommand = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($adminCommand))
        $adminProcess = Start-Process -FilePath $powershellExe -Verb RunAs -WindowStyle Hidden -PassThru -ArgumentList ('-NoProfile -NonInteractive -EncodedCommand ' + $encodedCommand)
        $null = $adminProcess.Handle
        if (-not $adminProcess.WaitForExit(120000)) { throw '数据库正在关闭，尚未完成。请稍等片刻再关电脑，或在 Windows 服务中查看 MySQL84。' }
        if ($adminProcess.ExitCode -ne 0) { throw '平台已关闭，但 MySQL84 数据库服务未能关闭（可能取消了管理员确认）。关电脑前请在 Windows 服务中停止 MySQL84。' }
    }
    (Get-Service -Name 'MySQL84').WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
}

function Start-DesktopDatabase {
    if (-not (Test-LocalMySql)) { return }
    $service = Get-Service -Name 'MySQL84' -ErrorAction Stop
    if ($service.Status -eq 'Running') { return }
    try {
        Start-Service -Name 'MySQL84' -ErrorAction Stop
    } catch {
        # Request Windows consent only for starting the fixed database service;
        # the web application continues to run with the user's normal rights.
        $adminCommand = '$ErrorActionPreference = ''Stop''; try { Start-Service -Name ''MySQL84''; (Get-Service -Name ''MySQL84'').WaitForStatus(''Running'', [TimeSpan]::FromSeconds(30)); exit 0 } catch { exit 1 }'
        $encodedCommand = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($adminCommand))
        $adminProcess = Start-Process -FilePath $powershellExe -Verb RunAs -WindowStyle Hidden -PassThru -ArgumentList ('-NoProfile -NonInteractive -EncodedCommand ' + $encodedCommand)
        $null = $adminProcess.Handle
        if (-not $adminProcess.WaitForExit(45000)) { throw '数据库启动尚未完成，请检查 Windows 服务 MySQL84 后重试。' }
        if ($adminProcess.ExitCode -ne 0) { throw 'MySQL84 数据库服务未能启动，请在 Windows 服务中查看原因后重试。' }
    }
    (Get-Service -Name 'MySQL84').WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
}

try {
    New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
    $scriptPath = Join-Path $projectRoot ($Action + '-Demo.ps1')
    $powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    if ($Action -eq 'Start') { Start-DesktopDatabase }
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + $scriptPath + '"'
    # Only open the browser after the existing startup readiness checks pass.
    if ($Action -eq 'Start') { $arguments += ' -NoBrowser' }
    $logPrefix = Join-Path $stateDir ('desktop-' + $Action.ToLowerInvariant() + '-' + $PID)
    $child = Start-Process -FilePath $powershellExe -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput ($logPrefix + '.stdout.log') -RedirectStandardError ($logPrefix + '.stderr.log')
    # Windows PowerShell needs the process handle cached to retain ExitCode.
    # Do not use Start-Process -Wait: it would also wait for the server descendants.
    $null = $child.Handle
    $child.WaitForExit()
    if ($child.ExitCode -ne 0) {
        $detail = Get-Content -LiteralPath ($logPrefix + '.stderr.log') -Raw -ErrorAction SilentlyContinue
        throw "操作未完成。详细原因：`n$detail`n日志：$logPrefix.stderr.log"
    }
    if ($Action -eq 'Start') {
        if (-not $NoBrowser) {
            $pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
            $managePath = Join-Path $projectRoot 'backend\manage.py'
            $launchJson = & $pythonExe -X utf8 $managePath desktop_login_url
            if ($LASTEXITCODE -ne 0) { throw '平台已启动，但桌面自动登录未能准备好。请在本地页面手动登录。' }
            $launchUrl = [string](($launchJson | ConvertFrom-Json).url)
            if ($launchUrl -notmatch '^http://127\.0\.0\.1:[0-9]+/v2/#/(?:desktop-login\?ticket=[A-Za-z0-9_-]{43}|setup)$') { throw '桌面登录地址无效。' }
            Start-Process $launchUrl
        }
        Write-Output 'Platform ready: http://127.0.0.1:8000/v2/'
    } else {
        $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
        if ($listener) {
            throw '端口 8000 仍有服务运行。请查看 tmp\run 下的日志；关闭按钮只处理本项目启动器记录的进程。'
        }
        Stop-DesktopDatabase
        Write-Output 'Platform and database stopped.'
        if (-not $Quiet) {
            $shell = New-Object -ComObject WScript.Shell
            $null = $shell.Popup("平台和数据库都已正常关闭。`n现在可以放心关电脑了。", 4, '工业锅炉智能优化平台', 64)
        }
    }
} catch {
    if (-not $Quiet) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup($_.Exception.Message, 0, ('工业锅炉智能优化平台：' + $label + '未完成'), 16)
    }
    Write-Error $_
    exit 1
}
