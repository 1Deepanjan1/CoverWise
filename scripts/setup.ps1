# One-time local setup: venv + Python deps, frontend deps, .env with random secrets.
. "$PSScriptRoot\common.ps1"
Set-Location $Root

Write-Host "== Checking prerequisites" -ForegroundColor Cyan
foreach ($cmd in 'py', 'node', 'npm', 'git') {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Write-Warning "$cmd not found on PATH" }
}

if (-not (Test-Path $Py)) {
    Write-Host "== Creating Python 3.12 virtual environment (.venv)" -ForegroundColor Cyan
    py -3.12 -m venv .venv
}
Write-Host "== Installing Python dependencies" -ForegroundColor Cyan
& $Py -m pip install -q --disable-pip-version-check -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if (-not (Test-Path (Join-Path $Root '.env'))) {
    Write-Host "== Creating .env with freshly generated secrets" -ForegroundColor Cyan
    function New-Secret { & $Py -c "import secrets; print(secrets.token_urlsafe(48))" }
    $content = Get-Content (Join-Path $Root '.env.example') -Raw -Encoding UTF8
    $content = $content -replace 'JWT_SECRET=.*', "JWT_SECRET=$(New-Secret)"
    $content = $content -replace 'INTERNAL_SERVICE_TOKEN=.*', "INTERNAL_SERVICE_TOKEN=$(New-Secret)"
    # Demo passwords are random per install (never a fixed value in the repository); they meet the
    # app's password rule (8+ characters, a letter and a digit).
    function New-DemoPassword([string]$Prefix) { & $Py -c "import secrets; print('$Prefix-' + secrets.token_urlsafe(9) + '7')" }
    $adminPw = New-DemoPassword 'Admin'
    $demoPw = New-DemoPassword 'Demo'
    $content = $content -replace 'ADMIN_PASSWORD=.*', "ADMIN_PASSWORD=$adminPw"
    $content = $content -replace 'DEMO_PASSWORD=.*', "DEMO_PASSWORD=$demoPw"
    foreach ($k in 'POSTGRES_SUPERUSER', 'AUTH_DB', 'CUSTOMER_DB', 'CATALOG_DB', 'QUOTE_DB', 'POLICY_DB', 'PAYMENT_DB', 'CLAIMS_DB', 'NOTIFICATION_DB') {
        $content = $content -replace "$($k)_PASSWORD=.*", "$($k)_PASSWORD=$(New-Secret)"
    }
    # UTF-8 without BOM (Windows PowerShell 5.1's -Encoding utf8 would add one).
    [System.IO.File]::WriteAllText((Join-Path $Root '.env'), $content, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "== Local demo logins (stored only in .env):" -ForegroundColor Cyan
    Write-Host "   admin@coverwise.test / $adminPw"
    Write-Host "   demo@coverwise.test  / $demoPw"
} else {
    Write-Host "== .env already exists (left unchanged)" -ForegroundColor Yellow
}

Write-Host "== Installing frontend dependencies" -ForegroundColor Cyan
Push-Location (Join-Path $Root 'frontend')
npm install --no-audit --no-fund
Pop-Location
New-Item -ItemType Directory -Force (Join-Path $Root 'data'), $LogDir | Out-Null
Write-Host "Setup complete. Next: .\scripts\start.ps1" -ForegroundColor Green
