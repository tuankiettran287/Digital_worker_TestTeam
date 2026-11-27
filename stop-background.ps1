param([ValidateRange(0, 65535)][int] $Port = 0)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$settings = Join-Path $projectRoot '.env'
if ($Port -eq 0) {
    $Port = if ($env:DW_PORT) { [int]$env:DW_PORT } else { 8765 }
    if (Test-Path -LiteralPath $settings) {
        foreach ($line in Get-Content -LiteralPath $settings) {
            if ($line -match '^\s*DW_PORT\s*=\s*(.*?)\s*$') {
                $Port = [int]$Matches[1].Trim('"').Trim("'")
            }
        }
    }
}
if ($Port -lt 1 -or $Port -gt 65535) { throw 'Set DW_PORT to a valid TCP port.' }

$pidPath = Join-Path $projectRoot "data\background\service-$Port.json"
if (!(Test-Path -LiteralPath $pidPath -PathType Leaf)) {
    Write-Host "No recorded background service on port $Port."
    return
}
$record = Get-Content -LiteralPath $pidPath -Raw | ConvertFrom-Json
$serverId = [int]$record.process_id
if ($serverId -le 0 -or $record.port -ne $Port -or "$($record.started)" -notmatch '^\d+$') {
    throw "Invalid service record at $pidPath."
}
$server = Get-CimInstance Win32_Process -Filter "ProcessId=$serverId"
if (!$server -or $server.CreationDate.ToUniversalTime().Ticks.ToString() -ne $record.started) {
    Remove-Item -LiteralPath $pidPath
    Write-Host "Recorded background service on port $Port has already exited."
    return
}
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$expected = '"{0}" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port {1}' -f $pythonPath, $Port
$expectedCommands = @($expected, "$expected --timeout-keep-alive 65")
$listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -OwningProcess $serverId -ErrorAction SilentlyContinue
if ($server.CommandLine -notin $expectedCommands -or !$listener) {
    throw "Recorded process $serverId could not be verified for this app on port $Port."
}
$process = Get-Process -Id $serverId
$null = $process.Handle
if ([Math]::Abs($process.StartTime.ToUniversalTime().Ticks - [long]$record.started) -gt 10) {
    throw "Recorded process $serverId changed before it could be stopped."
}
Stop-Process -InputObject $process
if (!$process.WaitForExit(5000)) { throw "Process $serverId did not exit." }
Remove-Item -LiteralPath $pidPath
Write-Host "Stopped the background service on port $Port."
