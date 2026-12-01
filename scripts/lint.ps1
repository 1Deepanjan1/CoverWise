# Code quality: Ruff (Python) + ESLint (frontend).
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
$failed = @()

Write-Host "== ruff check" -ForegroundColor Cyan
& $Py -m ruff check services api-gateway tests
if ($LASTEXITCODE -ne 0) { $failed += 'ruff' }

Write-Host "== eslint" -ForegroundColor Cyan
Push-Location (Join-Path $Root 'frontend')
$ErrorActionPreference = 'Continue'  # eslint warnings go to stderr; rely on exit code
npm run lint --silent
if ($LASTEXITCODE -ne 0) { $failed += 'eslint' }
Pop-Location

if ($failed.Count -gt 0) { Write-Host "Lint FAILED: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "Lint passed." -ForegroundColor Green
