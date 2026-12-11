<#
锅炉平台：MySQL84 可靠性设置（需管理员运行）。

不加参数：只显示当前设置和将要做的改动，不改任何东西。
-Apply：1) MySQL84 意外退出后自动重启（前两次 1 分钟后，第三次 5 分钟后；一天后重新计数）；
        2) 注册计划任务“锅炉平台-每日数据库备份”，每天定时运行 Nightly-Backup.ps1
           （数据库没在运行或 20 小时内已有备份时自动跳过，不删除任何旧备份）。
-Undo：撤销以上两项。
不涉及 Defender 等安全设置。背景见 docs/research/2026-10-29/mysql-crash/。
#>
param(
    [switch]$Apply,
    [switch]$Undo,
    [ValidatePattern('^\d{2}:\d{2}$')]
    [string]$BackupTime = '02:30'
)
$ErrorActionPreference = 'Stop'
$serviceName = 'MySQL84'
$taskName = '锅炉平台-每日数据库备份'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$backupScript = Join-Path $PSScriptRoot 'Nightly-Backup.ps1'
$powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

function Show-State {
    Write-Host '== 当前设置 =='
    $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
    if (-not $service) {
        Write-Host "未找到服务 $serviceName。"
    } else {
        Write-Host ('服务 {0}：{1}，启动类型 {2}' -f $serviceName, $service.Status, $service.StartType)
        & sc.exe qfailure $serviceName | Where-Object { $_.Trim() } | ForEach-Object { Write-Host ('  ' + $_.Trim()) }
        & sc.exe qfailureflag $serviceName | Where-Object { $_.Trim() } | ForEach-Object { Write-Host ('  ' + $_.Trim()) }
    }
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        $info = Get-ScheduledTaskInfo -TaskName $taskName
        Write-Host ('计划任务“{0}”：{1}；上次运行 {2}，结果 {3}；下次运行 {4}' -f $taskName, $task.State, $info.LastRunTime, $info.LastTaskResult, $info.NextRunTime)
    } else {
        Write-Host ('计划任务“{0}”：未注册' -f $taskName)
    }
}

function Test-Administrator {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

Show-State
if (-not $Apply -and -not $Undo) {
    Write-Host ''
    Write-Host '== 加 -Apply 时将要做的改动（本次没有改动任何设置） =='
    Write-Host ("1. sc.exe failure {0} reset= 86400 actions= restart/60000/restart/60000/restart/300000" -f $serviceName)
    Write-Host ("   sc.exe failureflag {0} 1   （服务带错误码停止时也执行恢复）" -f $serviceName)
    # Single quotes: PowerShell treats the Chinese curly quotes as string delimiters inside double-quoted strings.
    Write-Host ('2. 注册计划任务“{0}”：每天 {1} 运行 {2}；错过时间则开机后补跑；以当前用户身份、普通权限运行' -f $taskName, $BackupTime, $backupScript)
    Write-Host '撤销：加 -Undo 运行。'
    exit 0
}
if ($Apply -and $Undo) { throw '-Apply 和 -Undo 不能同时使用。' }
if (-not (Test-Administrator)) { throw '需要以管理员身份运行：右键“Windows PowerShell”→“以管理员身份运行”，再执行本脚本。' }

if ($Apply) {
    & sc.exe failure $serviceName reset= 86400 actions= restart/60000/restart/60000/restart/300000 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw ('设置服务恢复失败，sc.exe 退出码 ' + $LASTEXITCODE) }
    & sc.exe failureflag $serviceName 1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw ('设置 failureflag 失败，sc.exe 退出码 ' + $LASTEXITCODE) }
    $action = New-ScheduledTaskAction -Execute $powershellExe -WorkingDirectory $projectRoot `
        -Argument ('-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "{0}"' -f $backupScript)
    $trigger = New-ScheduledTaskTrigger -Daily -At $BackupTime
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Hours 2)
    $userId = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description '锅炉平台：MySQL84 在运行且 20 小时内没有新备份时，执行一次 backup_database。不删除旧备份。' -Force | Out-Null
    Write-Host ''
    Write-Host '已应用。'
} else {
    & sc.exe failure $serviceName reset= 0 actions= '""' | Out-Host
    & sc.exe failureflag $serviceName 0 | Out-Host
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    }
    Write-Host ''
    Write-Host '已撤销。'
}
Write-Host ''
Show-State
