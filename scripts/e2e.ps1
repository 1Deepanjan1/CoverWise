# Live suites against the running stack: contract, integration/authz, end-to-end journey.
# Requires scripts\start.ps1 to have been run (services must be healthy).
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
$down = @($Services | Where-Object { -not (Test-Health $_.Port) })
if ($down.Count -gt 0) { Write-Host "Services not healthy: $($down.Name -join ', '). Run scripts\start.ps1" -ForegroundColor Red; exit 1 }
$env:PYTHONPATH = Join-Path $Root 'services\common'
& $Py -m pytest tests -v -p no:cacheprovider
exit $LASTEXITCODE
