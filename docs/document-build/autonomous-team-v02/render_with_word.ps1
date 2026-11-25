$ErrorActionPreference = 'Stop'
$taskDocument = 'F:\Digital_worker\Digital Worker Testing - Tu chu va phoi hop v0.2.docx'
$taskRenderDir = 'F:\Digital_worker\docs\document-build\autonomous-team-v02\render'
$taskPdf = Join-Path $taskRenderDir 'document.pdf'
$taskPoppler = 'C:\Users\DELL\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\poppler\Library\bin\pdftoppm.exe'
New-Item -ItemType Directory -Path $taskRenderDir -Force | Out-Null
$taskWord = $null
$taskDoc = $null
try {
    $taskWord = New-Object -ComObject Word.Application
    $taskWord.Visible = $false
    $taskWord.DisplayAlerts = 0
    $taskWord.ScreenUpdating = $false
    $taskDoc = $taskWord.Documents.Open($taskDocument, $false, $true, $false)
    $taskDoc.Repaginate()
    $taskPageCount = $taskDoc.ComputeStatistics(2)
    $taskDoc.ExportAsFixedFormat($taskPdf, 17)
    Write-Output "Word rendered $taskPageCount pages"
} finally {
    if ($null -ne $taskDoc) {
        $taskDoc.Close(0)
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($taskDoc)
    }
    if ($null -ne $taskWord) {
        $taskWord.Quit(0)
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($taskWord)
    }
}
& $taskPoppler -png -r 140 $taskPdf (Join-Path $taskRenderDir 'page')
if ($LASTEXITCODE -ne 0) { throw 'Poppler rendering failed' }
Get-ChildItem -LiteralPath $taskRenderDir -Filter 'page-*.png' | Select-Object Name,Length
