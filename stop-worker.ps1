param()
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$configuredData = [Environment]::GetEnvironmentVariable('DW_DATA_DIR', 'Process')
$envPath = Join-Path $projectRoot '.env'
if ($null -eq $configuredData -and (Test-Path -LiteralPath $envPath -PathType Leaf)) {
    foreach ($line in Get-Content -LiteralPath $envPath -Encoding UTF8) {
        if ($line -cmatch '^\s*DW_DATA_DIR\s*=\s*(.*?)\s*$') {
            $configuredData = $Matches[1]
            if ($configuredData -match '^(["''])(.*)\1$') { $configuredData = $Matches[2] }
            break
        }
    }
}
if (!$configuredData) { $configuredData = 'data' }
if (![IO.Path]::IsPathRooted($configuredData)) { $configuredData = Join-Path $projectRoot $configuredData }
$dataPath = [IO.Path]::GetFullPath($configuredData)
$background = Join-Path $dataPath 'background'
$recordPath = Join-Path $background 'worker.json'
if (!(Test-Path -LiteralPath $recordPath -PathType Leaf)) {
    Write-Output 'No recorded headless worker.'
    exit 0
}

$record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($record.project_root -ne $projectRoot -or $record.data_dir -ne $dataPath -or
    $record.run_id -cnotmatch '^[a-f0-9]{32}$' -or "$($record.pid)" -notmatch '^[1-9][0-9]{0,9}$') {
    throw 'Worker record identity mismatch.'
}
if ($record.status -eq 'stopped') {
    Write-Output 'Recorded worker has already stopped.'
    exit 0
}
if ($record.status -ne 'running') { throw 'Invalid worker status in the record.' }
$worker = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
if (!$worker) {
    Write-Output 'Recorded worker has already exited.'
    exit 0
}
if ($worker.StartTime.ToFileTimeUtc().ToString() -ne $record.process_start_filetime -or $worker.Path -ne $record.process_image) {
    throw 'Worker process identity mismatch.'
}

$expectedStop = Join-Path $background "worker-stop-$($record.run_id)"
if ($record.stop_file -ne $expectedStop) { throw 'Stop request path mismatch.' }
$cim = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$record.pid)" -ErrorAction SilentlyContinue
if ($cim -and $cim.CommandLine) {
    $pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
    $expected = '"{0}" -m app.service --data-dir "{1}" --run-id {2} --pid-file "{3}" --stop-file "{4}"' -f
        $pythonPath, $dataPath.Replace('\', '/'), $record.run_id, $recordPath.Replace('\', '/'), $expectedStop.Replace('\', '/')
    if ($cim.CommandLine -ne $expected) { throw 'Worker command line identity mismatch.' }
}

$null = $worker.Handle
if (!(Test-Path -LiteralPath $expectedStop)) {
    [IO.File]::Open($expectedStop, [IO.FileMode]::CreateNew).Dispose()
}
if (!$worker.WaitForExit(20000)) {
    throw 'Graceful stop is pending. Check the worker record after active reads finish.'
}
Write-Output 'Headless worker stopped.'
