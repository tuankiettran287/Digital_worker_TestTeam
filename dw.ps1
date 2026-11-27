# Run backend Python modules from the workspace root, for example:
# .\dw.ps1 -m app.worker_cli --actor admin status
$ErrorActionPreference = 'Stop'
$pythonPath = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Create .venv and install backend/requirements.txt first.'
}
if (!$args.Count) { throw 'Provide Python arguments, for example: .\dw.ps1 -m app.worker_cli --help' }
Push-Location -LiteralPath $PSScriptRoot
try {
    & $pythonPath (Join-Path $PSScriptRoot 'backend/run.py') @args
    $resultCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $resultCode
