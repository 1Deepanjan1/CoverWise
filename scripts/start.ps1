# Start all 8 services + gateway (Uvicorn) and the Vite frontend as background processes.
param([switch]$NoFrontend)
. "$PSScriptRoot\common.ps1"
Assert-Venv
if (-not (Test-Path (Join-Path $Root '.env'))) { throw ".env missing. Run scripts\setup.ps1 first." }
New-Item -ItemType Directory -Force $LogDir, (Join-Path $Root 'data') | Out-Null

$env:PYTHONPATH = Join-Path $Root 'services\common'
$env:PYTHONUNBUFFERED = '1'
$pids = @{}
if (Test-Path $PidFile) { (Get-Content $PidFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $pids[$_.Name] = $_.Value } }

foreach ($s in $Services) {
    if (Test-Health $s.Port) { Write-Host ("{0,-22} already running on :{1}" -f $s.Name, $s.Port) -ForegroundColor Yellow; continue }
    $out = Join-Path $LogDir "$($s.Name).log"
    $err = Join-Path $LogDir "$($s.Name).err.log"
    $p = Start-Process -FilePath $Py -WorkingDirectory (Join-Path $Root $s.Dir) -WindowStyle Hidden -PassThru `
        -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', $s.Port, '--no-access-log' `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $pids[$s.Name] = $p.Id
    Write-Host ("{0,-22} starting on :{1} (pid {2})" -f $s.Name, $s.Port, $p.Id)
}

if (-not $NoFrontend) {
    $fe = Join-Path $Root 'frontend'
    $up = $false
    try { Invoke-WebRequest -Uri 'http://localhost:5173' -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true } catch {}
    if ($up) { Write-Host "frontend               already running on :5173" -ForegroundColor Yellow }
    else {
        $p = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', 'npm run dev' -WorkingDirectory $fe -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $LogDir 'frontend.log') -RedirectStandardError (Join-Path $LogDir 'frontend.err.log')
        $pids['frontend'] = $p.Id
        Write-Host "frontend               starting on :5173 (pid $($p.Id))"
    }
}
$pids | ConvertTo-Json | Set-Content $PidFile -Encoding utf8

Write-Host "`nWaiting for health checks..." -ForegroundColor Cyan
$deadline = (Get-Date).AddSeconds(60)
do {
    Start-Sleep -Seconds 2
    $down = @($Services | Where-Object { -not (Test-Health $_.Port) })
} while ($down.Count -gt 0 -and (Get-Date) -lt $deadline)

& "$PSScriptRoot\status.ps1"
if ($down.Count -gt 0) {
    Write-Warning "Not healthy: $($down.Name -join ', '). Check logs\<service>.err.log"
    exit 1
}
Write-Host "`nFrontend: http://localhost:5173   Gateway: http://localhost:8000   Docs: http://localhost:800X/docs" -ForegroundColor Green
