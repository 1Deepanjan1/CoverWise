# Upload the fictional policy PDFs (data-seed/knowledge) through the gateway and wait for indexing.
# Requires the stack to be running (scripts\start.ps1). Use -Reindex after changing extraction, chunking or the
# embedding model (AI_PROVIDER / AZURE_OPENAI_EMBEDDING_MODEL); it fails while any document is left in the old
# embedding space. -Status only reports the embedding spaces in the index.
param([switch]$Reindex, [switch]$Status)
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
if ($Status) { & $Py scripts\knowledge\seed_knowledge.py --status }
elseif ($Reindex) { & $Py scripts\knowledge\seed_knowledge.py --reindex }
else { & $Py scripts\knowledge\seed_knowledge.py }
exit $LASTEXITCODE
