# Upload the fictional policy PDFs (data-seed/knowledge) through the gateway and wait for indexing.
# Requires the stack to be running (scripts\start.ps1). Use -Reindex after changing extraction or chunking.
param([switch]$Reindex)
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
if ($Reindex) { & $Py scripts\knowledge\seed_knowledge.py --reindex } else { & $Py scripts\knowledge\seed_knowledge.py }
exit $LASTEXITCODE
