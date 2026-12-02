# Retrieval evaluation on tests\ai_eval\golden_questions.jsonl (stack running, knowledge seeded).
# Fails if recall@6 < 0.90 or an admin-only document is retrieved for a customer.
param([int]$K = 6)
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
& $Py tests\ai_eval\run_retrieval_eval.py --k $K
exit $LASTEXITCODE
