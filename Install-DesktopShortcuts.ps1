$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$desktopPath = [Environment]::GetFolderPath('Desktop')
$powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$launcherPath = Join-Path $projectRoot 'Desktop-Platform.ps1'
if (-not (Test-Path -LiteralPath $launcherPath)) { throw 'Desktop launcher is missing.' }
$shell = New-Object -ComObject WScript.Shell
$buttons = @(
    @{ Name = '启动锅炉平台'; Action = 'Start'; Icon = 16; Description = '启动工业锅炉智能优化平台并打开浏览器' },
    @{ Name = '关闭锅炉平台'; Action = 'Stop'; Icon = 27; Description = '关闭工业锅炉智能优化平台的网页服务和计算进程' }
)
foreach ($button in $buttons) {
    $shortcutPath = Join-Path $desktopPath ($button.Name + '.lnk')
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' + $launcherPath + '" -Action ' + $button.Action
    if (Test-Path -LiteralPath $shortcutPath) {
        $existing = $shell.CreateShortcut($shortcutPath)
        if ($existing.TargetPath -ne $powershellExe -or $existing.Arguments -ne $arguments) {
            throw "同名桌面快捷方式已存在且不是本项目创建的：$shortcutPath"
        }
    }
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $powershellExe
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $projectRoot
    $shortcut.Description = $button.Description
    $shortcut.IconLocation = (Join-Path $env:SystemRoot 'System32\shell32.dll') + ',' + $button.Icon
    $shortcut.WindowStyle = 7
    $shortcut.Save()
    Write-Output $shortcutPath
}
