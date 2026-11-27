param([ValidateRange(0, 65535)][int] $Port = 0)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$settings = Join-Path $projectRoot '.env'
if (Test-Path -LiteralPath $settings) {
    foreach ($line in Get-Content -LiteralPath $settings) {
        if ($line -match '^\s*(DW_[A-Z_]+)\s*=\s*(.*?)\s*$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim('"').Trim("'"), 'Process')
        }
    }
}
if ($Port -eq 0) {
    $Port = if ($env:DW_PORT) { [int]$env:DW_PORT } else { 8765 }
}
if ($Port -lt 1 -or $Port -gt 65535) { throw 'Set DW_PORT to a valid TCP port.' }

$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Create .venv and install requirements.txt before starting the background service. Use start.ps1 for initial setup.'
}
$statePath = Join-Path $projectRoot 'data\background'
New-Item -ItemType Directory -Force -Path $statePath | Out-Null
$pidPath = Join-Path $statePath "service-$Port.json"
$errorLog = Join-Path $statePath "service-$Port.stderr.log"
$outputLog = Join-Path $statePath "service-$Port.stdout.log"
$uvicornArgs = "-m uvicorn app.main:create_app --factory --host 127.0.0.1 --port $Port --timeout-keep-alive 65"

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port already has a listener. Stop the current service or use another port."
}
$startup = @{
    FilePath = $pythonPath
    ArgumentList = $uvicornArgs
    WorkingDirectory = Join-Path $projectRoot 'backend'
    WindowStyle = 'Hidden'
    RedirectStandardOutput = $outputLog
    RedirectStandardError = $errorLog
    PassThru = $true
}
$launcher = Start-Process @startup

$deadline = [DateTime]::UtcNow.AddSeconds(20)
do {
    Start-Sleep -Milliseconds 300
    $launcher.Refresh()
    if ($launcher.HasExited) { throw "Background service exited during startup. See $errorLog." }
    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (!$listener) { continue }
    $server = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    # On Windows the virtual environment launcher can spawn the base Python executable.
    if ($server -and ($server.ProcessId -eq $launcher.Id -or $server.ParentProcessId -eq $launcher.Id) -and
        $server.CommandLine -eq ('"{0}" {1}' -f $pythonPath, $uvicornArgs)) {
        @{
            process_id = $server.ProcessId
            started = $server.CreationDate.ToUniversalTime().Ticks.ToString()
            port = $Port
        } | ConvertTo-Json | Set-Content -LiteralPath $pidPath -Encoding UTF8
        Write-Host "Background service is listening on http://127.0.0.1:$Port"
        Write-Host "Logs are in $statePath"
        return
    }
} while ([DateTime]::UtcNow -lt $deadline)

throw "Could not verify the background service on port $Port. See $errorLog."
