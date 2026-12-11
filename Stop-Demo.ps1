$ErrorActionPreference = 'Stop'

# Close the owned public entry before stopping this project's local services.
$shareLauncher = Join-Path $PSScriptRoot 'Desktop-Share.ps1'
if (Test-Path -LiteralPath $shareLauncher) {
    & $shareLauncher -Action Stop -Quiet
}

function ConvertTo-ProcessCreationUtc($Value) {
    # PowerShell versions deserialize JSON dates differently. Keep an existing
    # DateTime's Kind instead of formatting and reparsing it in the local zone.
    if ($Value -is [DateTimeOffset]) { return $Value.UtcDateTime }
    if ($Value -is [DateTime]) {
        if ($Value.Kind -eq [DateTimeKind]::Unspecified) {
            throw 'Process creation time has no time zone. No process was stopped.'
        }
        return $Value.ToUniversalTime()
    }
    if ($Value -is [string] -and $Value.Trim() -match '(?:Z|[+-]\d{2}:\d{2})$') {
        return [DateTimeOffset]::Parse($Value, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::None).UtcDateTime
    }
    throw 'Process creation time is invalid or has no time zone. No process was stopped.'
}

function Test-ProcessCreationTime($Actual, $Recorded) {
    $actualUtc = ConvertTo-ProcessCreationUtc $Actual
    $recordedUtc = ConvertTo-ProcessCreationUtc $Recorded
    return [Math]::Abs(($actualUtc - $recordedUtc).TotalSeconds) -le 2
}

$stateFile = Join-Path $PSScriptRoot 'tmp\run\server.json'
if (-not (Test-Path -LiteralPath $stateFile)) { Write-Host 'No launcher-owned server record.'; exit 0 }
# Windows PowerShell 5 reads BOM-less files in the ANSI code page, which corrupts the
# non-ASCII project path in the record (PowerShell 7 writes UTF-8 without BOM).
# Read explicitly as UTF-8; a BOM, if present, is still recognised.
$record = [System.IO.File]::ReadAllText($stateFile, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
$expectedExe = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if ($record.project -ne $PSScriptRoot -or $record.executable -ne $expectedExe) { throw 'Server record does not belong to this project.' }
$processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($record.process_id)" -ErrorAction SilentlyContinue
if ($processInfo -and $record.created_at -and -not (Test-ProcessCreationTime $processInfo.CreationDate $record.created_at)) { throw 'Recorded process ID has been reused. No process was stopped.' }
if ($record.kind -eq 'supervisor' -and $processInfo -and $processInfo.ExecutablePath -eq $expectedExe -and $processInfo.CommandLine -match 'operations.supervisor') {
    $stopFile = Join-Path $PSScriptRoot 'tmp\run\stop.request'
    [System.IO.File]::WriteAllText($stopFile, 'stop')
    $stopped = $false
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 500
        if (-not (Get-Process -Id $record.process_id -ErrorAction SilentlyContinue)) { $stopped = $true; break }
    }
    if (-not $stopped) { throw 'Supervisor has not stopped. No unrelated process was terminated; inspect tmp/run/supervisor.json.' }
    Write-Host 'STEAMLAB web, calculation worker, warning monitor and forecast trainer stopped.'
} elseif ($processInfo -and $processInfo.ExecutablePath -eq $expectedExe -and $processInfo.CommandLine -match 'backend[/\\]manage.py' -and $processInfo.CommandLine -match '127.0.0.1:8000') {
    # Windows venv python.exe can be a launcher whose real interpreter is a child.
    # Only terminate descendants that repeat this project's exact Python command.
    $owned = [System.Collections.Generic.List[object]]::new()
    $pending = [System.Collections.Generic.Queue[object]]::new()
    $pending.Enqueue($processInfo)
    while ($pending.Count -gt 0) {
        $parentInfo = $pending.Dequeue()
        $owned.Add($parentInfo)
        foreach ($childInfo in @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($parentInfo.ProcessId)" -ErrorAction SilentlyContinue)) {
            if ($childInfo.CreationDate -ge $parentInfo.CreationDate -and $childInfo.CommandLine -match [Regex]::Escape($expectedExe) -and $childInfo.CommandLine -match 'backend[/\\]manage.py' -and $childInfo.CommandLine -match 'runserver' -and $childInfo.CommandLine -match '127.0.0.1:8000') {
                $pending.Enqueue($childInfo)
            }
        }
    }
    for ($index = $owned.Count - 1; $index -ge 0; $index--) {
        $ownedInfo = $owned[$index]
        $currentInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($ownedInfo.ProcessId)" -ErrorAction SilentlyContinue
        if ($currentInfo -and $currentInfo.CreationDate -eq $ownedInfo.CreationDate -and $currentInfo.CommandLine -eq $ownedInfo.CommandLine) {
            Stop-Process -Id $ownedInfo.ProcessId -ErrorAction SilentlyContinue
        }
    }
    Write-Host 'STEAMLAB server stopped.'
} elseif ($processInfo) { throw 'Process identity changed. No process was stopped.' }
else { Write-Host 'The recorded server has already stopped.' }
