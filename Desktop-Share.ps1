param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Start', 'Stop')]
    [string]$Action,
    [switch]$NoBrowser,
    [switch]$Quiet
)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$shareScript = Join-Path $projectRoot 'scripts\temporary_share.py'
$stateDir = Join-Path $projectRoot 'tmp\share'
$stateFile = Join-Path $stateDir 'session.json'

function Read-ShareState {
    if (Test-Path -LiteralPath $stateFile) {
        return ([IO.File]::ReadAllText($stateFile) | ConvertFrom-Json)
    }
    return $null
}

function Show-ShareUrl($Share) {
    $url = [string]$Share.url
    if ($url -notmatch '^https://[a-z0-9-]+\.tunnelhunt\.ru$') { throw '临时网址格式不正确。' }
    # A local text file remains available if the clipboard or browser is busy.
    [IO.File]::WriteAllText((Join-Path $stateDir '当前临时网址.txt'), ($url + '/v2/#/overview'))
    if (-not $Quiet) {
        try { Set-Clipboard -Value ($url + '/v2/#/overview') } catch { }
    }
    if (-not $NoBrowser) { Start-Process ($url + '/v2/#/overview') }
    Write-Output ($url + '/v2/#/overview')
    if (-not $Quiet) {
        $planNotice = if ($Share.account_plan -eq 'free') {
            '免费账户线路：官方单次最多 4 小时，每月 1 GB。实际套餐和剩余额度以服务商后台为准。'
        } else {
            '俄罗斯线路的免注册连接最多 15 分钟、100 MB；需要更长时间时，可绑定服务商免费账户。'
        }
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup("临时网址已开启（只读查看）：`n`n$url/v2/#/overview`n`n网址已保存并尝试复制到剪贴板。`n$planNotice`n不用时双击桌面的关闭临时网址。关闭浏览器标签页不会停止访问。", 0, '临时网址已开启', 64)
    }
}

try {
    if ($Action -eq 'Stop') {
        & $pythonExe $shareScript --stop
        if ($LASTEXITCODE -ne 0) { throw '临时访问未确认关闭，请查看 tmp\share 日志。' }
        $urlFile = Join-Path $stateDir '当前临时网址.txt'
        if (Test-Path -LiteralPath $urlFile) { [IO.File]::WriteAllText($urlFile, '临时网址已关闭。下次开启会生成新的网址。') }
        if (-not $Quiet) {
            $shell = New-Object -ComObject WScript.Shell
            $null = $shell.Popup('临时网址和公网隧道已关闭。本机平台可继续使用。', 4, '临时访问已关闭', 64)
        }
        return
    }
    $planJson = & $pythonExe $shareScript --show-plan
    if ($LASTEXITCODE -ne 0) { throw '无法核对临时线路的账户配置，请查看项目绑定记录。' }
    $desiredPlan = $planJson | ConvertFrom-Json
    $existing = Read-ShareState
    if ($existing -and $existing.status -eq 'ready' -and
        (($existing.account_plan -and $existing.account_plan -ne $desiredPlan.account_plan) -or
         (-not $existing.account_plan -and $desiredPlan.account_plan -ne 'guest') -or
         ($existing.public_key_fingerprint -and $existing.public_key_fingerprint -ne $desiredPlan.public_key_fingerprint))) {
        # A newly registered key must establish a new provider-side session.
        & $pythonExe $shareScript --stop
        if ($LASTEXITCODE -ne 0) { throw '未确认旧临时线路关闭，未建立新的账户连接。' }
        $existing = $null
    }
    if ($existing -and $existing.status -eq 'ready') {
        try {
            $gateway = Invoke-RestMethod -Uri 'http://127.0.0.1:8010/__share_health' -TimeoutSec 2
            if ($gateway.application -eq 'boiler-readonly-share' -and $gateway.session_id -eq $existing.session_id) {
                Show-ShareUrl $existing
                return
            }
        } catch { }
    }
    # Read-only sharing can use an already-running web app and database even
    # when background training is unavailable. Keep that degraded status visible.
    & $pythonExe $shareScript --check-local
    $localViewReady = $LASTEXITCODE -eq 0
    if (-not $localViewReady) {
        & (Join-Path $projectRoot 'Desktop-Platform.ps1') -Action Start -NoBrowser -Quiet
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw '本机平台未能启动。' }
        & $pythonExe $shareScript --check-local
        if ($LASTEXITCODE -ne 0) { throw '本机网页或数据库尚未就绪，请查看平台服务状态。' }
    }
    New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
    $sessionId = [Guid]::NewGuid().ToString('N')
    $arguments = '"' + $shareScript + '" --session-id ' + $sessionId
    $child = Start-Process -FilePath $pythonExe -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $stateDir ('launcher-' + $sessionId + '.stdout.log')) -RedirectStandardError (Join-Path $stateDir ('launcher-' + $sessionId + '.stderr.log'))
    $deadline = [DateTime]::UtcNow.AddSeconds(50)
    while ([DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $share = Read-ShareState
        if ($share -and $share.session_id -eq $sessionId) {
            if ($share.status -eq 'ready') { Show-ShareUrl $share; return }
            if ($share.status -eq 'failed') { throw $share.reason }
        }
        if ($child.HasExited) {
            $detail = Get-Content -LiteralPath (Join-Path $stateDir ('launcher-' + $sessionId + '.stderr.log')) -Raw -ErrorAction SilentlyContinue
            throw "临时网址启动未完成：$detail"
        }
    }
    # Do not leave a connecting tunnel alive after reporting a timeout.
    $share = Read-ShareState
    if ($share -and $share.session_id -eq $sessionId) {
        & $pythonExe $shareScript --stop
    }
    throw '临时网址连接超时，请查看 tmp\share\tunnel.log。'
} catch {
    if (-not $Quiet) {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup($_.Exception.Message, 0, '临时访问未完成', 16)
    }
    Write-Error $_
    exit 1
}
