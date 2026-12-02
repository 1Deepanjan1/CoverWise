# Two tiny Azure OpenAI calls to verify .env settings (endpoint, key, API version, deployments).
# Prints latency, token usage and embedding size; never prints the key. Cost: a fraction of a cent.
. "$PSScriptRoot\common.ps1"
Assert-Venv
Set-Location $Root
& $Py scripts\ai\check_azure_openai.py
exit $LASTEXITCODE
