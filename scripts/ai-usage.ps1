# Today's Azure OpenAI token usage, estimated cost, remaining daily budget and active cost guards.
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
& $Py scripts\ai\ai_usage.py
exit $LASTEXITCODE
