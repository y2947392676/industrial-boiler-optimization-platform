$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$desktopPath = [Environment]::GetFolderPath('Desktop')
$powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$launcherPath = Join-Path $projectRoot 'Desktop-Share.ps1'
$shell = New-Object -ComObject WScript.Shell
foreach ($button in @(
    @{ Name = '开启临时网址'; Action = 'Start'; Icon = 13; Description = '启动本机平台和临时只读网址，显示并复制网址' },
    @{ Name = '关闭临时网址'; Action = 'Stop'; Icon = 27; Description = '停止临时网址和公网隧道，本机平台继续运行' }
)) {
    $shortcutPath = Join-Path $desktopPath ($button.Name + '.lnk')
    $arguments = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' + $launcherPath + '" -Action ' + $button.Action
    if (Test-Path -LiteralPath $shortcutPath) {
        $existing = $shell.CreateShortcut($shortcutPath)
        if ($existing.TargetPath -ne $powershellExe -or $existing.Arguments -ne $arguments) { throw "同名快捷方式不是本项目创建的：$shortcutPath" }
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
