# Unit tests: every service + gateway (pytest, isolated temp SQLite DBs) and the frontend (Vitest).
param([switch]$SkipFrontend)
. "$PSScriptRoot\common.ps1"
Assert-Venv
$failed = @()
$env:PYTHONPATH = Join-Path $Root 'services\common'

Write-Host "`n== pytest services/common (coverwise_common + coverwise_ai)" -ForegroundColor Cyan
Push-Location (Join-Path $Root 'services\common')
& $Py -m pytest -q -p no:cacheprovider
if ($LASTEXITCODE -ne 0) { $failed += 'common' }
Pop-Location

foreach ($s in $Services) {
    Write-Host "`n== pytest $($s.Name)" -ForegroundColor Cyan
    Push-Location (Join-Path $Root $s.Dir)
    & $Py -m pytest -q -p no:cacheprovider
    if ($LASTEXITCODE -ne 0) { $failed += $s.Name }
    Pop-Location
}

if (-not $SkipFrontend) {
    Write-Host "`n== vitest frontend" -ForegroundColor Cyan
    Push-Location (Join-Path $Root 'frontend')
    $ErrorActionPreference = 'Continue'  # npm/vitest write progress to stderr; rely on exit code
    npm test --silent
    if ($LASTEXITCODE -ne 0) { $failed += 'frontend' }
    Pop-Location
}

if ($failed.Count -gt 0) { Write-Host "`nFAILED: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "`nAll unit test suites passed." -ForegroundColor Green
