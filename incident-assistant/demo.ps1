# Replays incident RCA-001 twice and writes two Markdown reports.
# Free and offline: no AWS, no paid AI. Run from the incident-assistant folder:
#   powershell -ExecutionPolicy Bypass -File .\demo.ps1
$python = ".\.venv\Scripts\python.exe"

Write-Host "1/3  Running the tests..." -ForegroundColor Cyan
& $python -m pytest -q
if ($LASTEXITCODE -ne 0) { Write-Host "Tests failed. Stopping." -ForegroundColor Red; exit 1 }

Write-Host "2/3  Case A: evidence WITH the Git diff" -ForegroundColor Cyan
& $python -m assistant.cli --case fixtures\rca-001-with-diff --source mcp
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "3/3  Case B: evidence WITHOUT the Git diff" -ForegroundColor Cyan
& $python -m assistant.cli --case fixtures\rca-001-no-diff --source mcp
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host ""
Write-Host "Done. Open the reports:" -ForegroundColor Green
Get-ChildItem reports\*.md | ForEach-Object { Write-Host "  $($_.FullName)" }