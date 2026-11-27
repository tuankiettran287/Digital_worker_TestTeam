param(
    [ValidateRange(1,65535)][int] $Port = 8765,
    [string] $DataDir = '',
    [switch] $Stop,
    [switch] $OpenBrowser
)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
if (!$DataDir) { $DataDir = Join-Path $projectRoot 'data\ui-demo' }
if (![IO.Path]::IsPathRooted($DataDir)) { $DataDir = Join-Path $projectRoot $DataDir }
$dataPath = [IO.Path]::GetFullPath($DataDir)
$controlPath = Join-Path $dataPath 'background'
$recordPath = Join-Path $controlPath "dashboard-$Port.json"
$url = "http://127.0.0.1:$Port"

function Read-VerifiedDashboard {
    if (!(Test-Path -LiteralPath $recordPath -PathType Leaf)) { return $null }
    $record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.project_root -ne $projectRoot -or $record.data_dir -ne $dataPath -or
        [int]$record.port -ne $Port -or "$($record.process_id)" -notmatch '^[1-9][0-9]{0,9}$') {
        throw 'Dashboard record identity mismatch.'
    }
    $process = Get-Process -Id ([int]$record.process_id) -ErrorAction SilentlyContinue
    if (!$process) { return $null }
    if ($process.StartTime.ToFileTimeUtc().ToString() -ne $record.process_start_filetime -or
        $process.Path -ne $record.process_image) {
        throw 'Dashboard process identity mismatch. Refusing to control this PID.'
    }
    return $process
}

if ($Stop) {
    $process = Read-VerifiedDashboard
    if ($process) {
        Stop-Process -Id $process.Id
        $process.WaitForExit(10000) | Out-Null
        if (!$process.HasExited) { throw 'Dashboard stop is still pending.' }
        Write-Output 'UI demo stopped.'
    } else {
        Write-Output 'No running UI demo recorded.'
    }
    if (Test-Path -LiteralPath $recordPath -PathType Leaf) { Remove-Item -LiteralPath $recordPath }
    return
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    $process = Read-VerifiedDashboard
    if (!$process) { throw "Port $Port is already in use. Choose another -Port." }
    $health = Invoke-RestMethod "$url/api/health" -TimeoutSec 5
    if (!$health.ui_demo -or $health.mail_enabled) { throw 'Existing process is not a mail-disabled UI demo.' }
    Write-Output "UI demo is running at $url"
    if ($OpenBrowser) { Start-Process $url }
    return
}

$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Install requirements.txt into .venv before starting the UI demo.'
}
New-Item -ItemType Directory -Force -Path $controlPath | Out-Null
$outputLog = Join-Path $controlPath "dashboard-$Port.stdout.log"
$errorLog = Join-Path $controlPath "dashboard-$Port.stderr.log"
$arguments = "-m uvicorn app.main:create_app --factory --host 127.0.0.1 --port $Port --timeout-keep-alive 65"
$environmentBefore = @{}
try {
    # Preserve the caller's environment; settings only configure this child.
    $settings = Join-Path $projectRoot '.env'
    if (Test-Path -LiteralPath $settings -PathType Leaf) {
        foreach ($line in Get-Content -LiteralPath $settings -Encoding UTF8) {
            if ($line -cmatch '^\s*(DW_[A-Z_0-9]+)\s*=\s*(.*?)\s*$') {
                $name = $Matches[1]
                $value = $Matches[2]
                if ($value -match '^(["''])(.*)\1$') { $value = $Matches[2] }
                if ($null -eq [Environment]::GetEnvironmentVariable($name, 'Process')) {
                    $environmentBefore[$name] = $null
                    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
                }
            }
        }
    }
    foreach ($entry in @{DW_DATA_DIR=$dataPath; DW_UI_DEMO='1'; DW_MAIL_MODE='disabled'}.GetEnumerator()) {
        if (!$environmentBefore.ContainsKey($entry.Key)) {
            $environmentBefore[$entry.Key] = [Environment]::GetEnvironmentVariable($entry.Key, 'Process')
        }
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process')
    }
    $launcher = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory (Join-Path $projectRoot 'backend') `
        -WindowStyle Hidden -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog -PassThru
} finally {
    foreach ($entry in $environmentBefore.GetEnumerator()) {
        [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process')
    }
}

$deadline = [DateTime]::UtcNow.AddSeconds(25)
do {
    Start-Sleep -Milliseconds 250
    $launcher.Refresh()
    if ($launcher.HasExited) { throw "UI demo exited during startup. See $errorLog" }
    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (!$listener) { continue }
    $server = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if (!$server -or ($server.ProcessId -ne $launcher.Id -and $server.ParentProcessId -ne $launcher.Id)) { continue }
    if ($server.CommandLine -ne ('"{0}" {1}' -f $pythonPath,$arguments)) { continue }
    try { $health = Invoke-RestMethod "$url/api/health" -TimeoutSec 3 } catch { continue }
    if (!$health.ui_demo -or $health.mail_enabled) { throw 'UI demo must start with outbound mail disabled.' }
    $process = Get-Process -Id $server.ProcessId
    @{
        project_root=$projectRoot; data_dir=$dataPath; port=$Port; process_id=$process.Id
        process_start_filetime=$process.StartTime.ToFileTimeUtc().ToString(); process_image=$process.Path
    } | ConvertTo-Json | Set-Content -LiteralPath $recordPath -Encoding UTF8
    Write-Output "UI demo is running at $url"
    Write-Output 'Outbound mail is disabled. No project or sample issues were created.'
    Write-Output "Sign in with username and password from $dataPath\bootstrap-login.json"
    Write-Output "Stop with: .\start-demo.ps1 -Port $Port -DataDir `"$dataPath`" -Stop"
    if ($OpenBrowser) { Start-Process $url }
    return
} while ([DateTime]::UtcNow -lt $deadline)

throw "Could not verify the UI demo on port $Port. See $errorLog"
