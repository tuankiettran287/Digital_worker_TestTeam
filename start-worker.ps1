param()
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Create .venv and install requirements.txt before starting the worker.'
}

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
[void][IO.Directory]::CreateDirectory($background)
$recordPath = Join-Path $background 'worker.json'

if (Test-Path -LiteralPath $recordPath -PathType Leaf) {
    $old = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($old.status -eq 'running' -and "$($old.pid)" -match '^[1-9][0-9]{0,9}$') {
        $previous = Get-Process -Id ([int]$old.pid) -ErrorAction SilentlyContinue
        if ($previous -and (!$old.process_start_filetime -or
            $previous.StartTime.ToFileTimeUtc().ToString() -eq $old.process_start_filetime)) {
            throw 'A recorded worker is still running.'
        }
    }
}

$runId = [Guid]::NewGuid().ToString('N')
$stopPath = Join-Path $background "worker-stop-$runId"
$arguments = '-m app.service --data-dir "{0}" --run-id {1} --pid-file "{2}" --stop-file "{3}"' -f
    $dataPath.Replace('\', '/'), $runId, $recordPath.Replace('\', '/'), $stopPath.Replace('\', '/')
$launch = @{
    FilePath = $pythonPath
    ArgumentList = $arguments
    WorkingDirectory = Join-Path $projectRoot 'backend'
    WindowStyle = 'Hidden'
    RedirectStandardOutput = Join-Path $background 'worker.stdout.log'
    RedirectStandardError = Join-Path $background 'worker.stderr.log'
    PassThru = $true
}
$launcher = Start-Process @launch
$deadline = [DateTime]::UtcNow.AddSeconds(15)
do {
    Start-Sleep -Milliseconds 200
    if (Test-Path -LiteralPath $recordPath -PathType Leaf) {
        $record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($record.run_id -eq $runId -and $record.status -eq 'running' -and
            "$($record.pid)" -match '^[1-9][0-9]{0,9}$') {
            $worker = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
            if ($worker -and $worker.StartTime.ToFileTimeUtc().ToString() -eq $record.process_start_filetime -and
                $worker.Path -eq $record.process_image) {
                Write-Output 'Headless Digital Worker is running.'
                exit 0
            }
        }
    }
    $launcher.Refresh()
    if ($launcher.HasExited) {
        throw "Worker exited. Check for an existing service using this data directory, then see $background\worker.stderr.log."
    }
} while ([DateTime]::UtcNow -lt $deadline)
throw "Worker startup could not be confirmed. See $background\worker.stderr.log."
