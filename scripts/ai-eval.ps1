# Retrieval evaluation on tests\ai_eval\golden_questions.jsonl (stack running, knowledge seeded).
# Fails if recall@6 < 0.90 or an admin-only document is retrieved for a customer.
# -Answers also runs the answer evaluation (grounding, citations, refusals) through the chat pipeline.
# With the default fake provider it is free; with Azure configured every question is a paid model call.
param([int]$K = 6, [switch]$Answers)
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
& $Py tests\ai_eval\run_retrieval_eval.py --k $K
$code = $LASTEXITCODE
if ($Answers) {
    & $Py tests\ai_eval\run_answer_eval.py
    if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE }
}
exit $code
