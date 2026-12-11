<#
锅炉平台统一运维入口。双击根目录“平台运维.cmd”打开菜单，或带一个参数运行：
  status  查看网页与后台服务、MySQL84、最近备份和最近恢复演练
  start   启动平台（需要时先启动 MySQL84，同桌面“启动锅炉平台”）
  stop    关闭平台并正常关闭 MySQL84（同桌面“关闭锅炉平台”）
  backup  立即做一次数据库在线备份（MySQL84 需在运行）
  drill   在新建的临时 MySQL 实例上演练恢复最新备份（不连接正式库）
  build   重新构建前端
  admin   查看 MySQL 可靠性设置；应用需以管理员身份运行 Set-MySQLResilience.ps1 -Apply
原有各 .cmd 入口和桌面快捷方式保留不变。
#>
param(
    [ValidateSet('menu', 'status', 'start', 'stop', 'backup', 'drill', 'build', 'admin')]
    [string]$Command = 'menu'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'

function Show-Status {
    Write-Host '== 平台服务 =='
    try {
        $reply = Invoke-WebRequest -UseBasicParsing -TimeoutSec 4 -Uri 'http://127.0.0.1:8000/api/ops/health/'
        $content = $reply.Content
    } catch {
        # The health endpoint answers 503 while a service is degraded; keep its body.
        $content = $null
        if ($_.Exception.Response) {
            $reader = New-Object IO.StreamReader($_.Exception.Response.GetResponseStream())
            $content = $reader.ReadToEnd()
        }
    }
    if ($content) {
        $health = $content | ConvertFrom-Json
        foreach ($pair in @(@('web', '网页'), @('database', '数据库'), @('worker', '计算服务'), @('alerts', '预警监测'), @('trainer', '模型训练'))) {
            $item = $health.($pair[0])
            Write-Host ('  {0}：{1}' -f $pair[1], $(if ($item) { $item.status } else { '未知' }))
        }
    } else {
        Write-Host '  平台没有在运行（http://127.0.0.1:8000 无响应）。'
    }
    $service = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
    Write-Host ('== MySQL84：{0} ==' -f $(if ($service) { $service.Status } else { '未安装' }))
    $latest = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'backups') -Filter 'boiler-mysql-*.manifest.json' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latest) {
        $manifest = [IO.File]::ReadAllText($latest.FullName) | ConvertFrom-Json
        Write-Host ('== 最近备份：{0}，{1:N0} MB，创建于 {2} ==' -f $manifest.filename, ($manifest.size_bytes / 1MB), $latest.LastWriteTime)
    } else {
        Write-Host '== 最近备份：没有找到 MySQL 备份 =='
    }
    $drill = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'tmp\restore-drills') -Filter 'restore-drill.json' -File -Recurse -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($drill) {
        $result = [IO.File]::ReadAllText($drill.FullName) | ConvertFrom-Json
        Write-Host ('== 最近恢复演练：{0}，备份 {1}，{2} ==' -f $result.status, (Split-Path -Leaf $result.backup), $drill.LastWriteTime)
    } else {
        Write-Host '== 最近恢复演练：本机 tmp\restore-drills 中没有记录 =='
    }
}

function Invoke-Backup {
    $service = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
    if (-not $service -or $service.Status -ne 'Running') { throw 'MySQL84 没有在运行，无法备份。先启动平台（start）。' }
    & $python -X utf8 (Join-Path $projectRoot 'backend\manage.py') backup_database
    if ($LASTEXITCODE -ne 0) { throw ('备份失败，退出码 ' + $LASTEXITCODE) }
}

function Invoke-Drill {
    $latest = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'backups') -Filter 'boiler-mysql-*.sql' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $latest) { throw '没有找到 MySQL 备份文件。' }
    $output = Join-Path $projectRoot ('tmp\restore-drills\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Write-Host ('演练备份 {0}，结果写到 {1}。大约需要 1–3 分钟。' -f $latest.Name, $output)
    & $python -X utf8 (Join-Path $projectRoot 'scripts\restore_drill.py') --backup $latest.FullName --output $output
    if ($LASTEXITCODE -ne 0) { throw ('恢复演练未通过，详见 ' + (Join-Path $output 'restore-drill.json')) }
}

function Invoke-OpsCommand([string]$name) {
    switch ($name) {
        'status' { Show-Status }
        'start' { & (Join-Path $projectRoot 'Desktop-Platform.ps1') -Action Start }
        'stop' { & (Join-Path $projectRoot 'Desktop-Platform.ps1') -Action Stop }
        'backup' { Invoke-Backup }
        'drill' { Invoke-Drill }
        'build' { & cmd.exe /c (Join-Path $projectRoot '重新构建前端.cmd') }
        'admin' {
            & (Join-Path $PSScriptRoot 'Set-MySQLResilience.ps1')
            Write-Host ''
            Write-Host ('要应用，请右键“Windows PowerShell”选“以管理员身份运行”，执行：& ''{0}'' -Apply' -f (Join-Path $PSScriptRoot 'Set-MySQLResilience.ps1'))
        }
    }
}

if ($Command -ne 'menu') {
    Invoke-OpsCommand $Command
    exit 0
}
$choices = [ordered]@{ '1' = @('status', '查看状态'); '2' = @('start', '启动平台'); '3' = @('stop', '关闭平台和数据库');
                       '4' = @('backup', '立即备份数据库'); '5' = @('drill', '恢复演练（临时实例）'); '6' = @('build', '重新构建前端');
                       '7' = @('admin', 'MySQL 可靠性设置') }
while ($true) {
    Write-Host ''
    Write-Host '==== 锅炉平台运维 ===='
    foreach ($key in $choices.Keys) { Write-Host ('  {0}. {1}' -f $key, $choices[$key][1]) }
    Write-Host '  0. 退出'
    $answer = Read-Host '请输入编号'
    if ($answer -eq '0' -or [string]::IsNullOrWhiteSpace($answer)) { break }
    if (-not $choices.Contains($answer)) { Write-Host '没有这个编号。'; continue }
    try { Invoke-OpsCommand $choices[$answer][0] } catch { Write-Host ('出错：' + $_.Exception.Message) -ForegroundColor Red }
}
