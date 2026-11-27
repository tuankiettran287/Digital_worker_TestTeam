param([int] $Port = 0)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (Test-Path -LiteralPath (Join-Path $projectRoot '.env')) {
    foreach ($line in Get-Content -LiteralPath (Join-Path $projectRoot '.env')) {
        if ($line -match '^\s*(DW_[A-Z_]+)\s*=\s*(.*?)\s*$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim('"').Trim("'"), 'Process')
        }
    }
}
if ($Port -eq 0) {
    $Port = if ($env:DW_PORT) { [int]$env:DW_PORT } else { 8765 }
}
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $pythonPath)) {
    python -m venv (Join-Path $projectRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create Python environment.' }
}
& $pythonPath -m pip install -r (Join-Path $projectRoot 'backend/requirements.txt') --quiet
if ($LASTEXITCODE -ne 0) { throw 'Could not install dependencies.' }
& $pythonPath -c 'import sys; sys.path.insert(0,"backend"); from app.service import data_directory; from app.store import Store; p=data_directory(); s=Store(p/"digital-worker.sqlite3"); s.bootstrap(p)'
if ($LASTEXITCODE -ne 0) { throw 'Could not initialize local accounts.' }
$dataPath = if ($env:DW_DATA_DIR) { $env:DW_DATA_DIR } else { Join-Path $projectRoot 'data' }
if (![IO.Path]::IsPathRooted($dataPath)) { $dataPath = Join-Path $projectRoot $dataPath }
$dataPath = [IO.Path]::GetFullPath($dataPath)
Write-Host ('Open http://127.0.0.1:' + $Port)
Write-Host ('Initial username/password are in ' + (Join-Path $dataPath 'bootstrap-login.json'))
Write-Host 'Use Ctrl+C to stop. Existing work will be retained.'
& $pythonPath -m uvicorn app.main:create_app --factory --app-dir (Join-Path $projectRoot 'backend') --host 127.0.0.1 --port $Port --timeout-keep-alive 65
