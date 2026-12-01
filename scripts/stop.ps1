# Stop all CoverWise processes started by start.ps1 (only those PIDs / ports — nothing else).
. "$PSScriptRoot\common.ps1"

function Stop-Tree([int]$ProcessId) {
    # taskkill /T stops the process and its children (uvicorn workers, node under cmd).
    & taskkill.exe /PID $ProcessId /T /F 2>$null | Out-Null
}

if (Test-Path $PidFile) {
    $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($prop in $pids.PSObject.Properties) {
        if (Get-Process -Id $prop.Value -ErrorAction SilentlyContinue) {
            Stop-Tree $prop.Value
            Write-Host ("stopped {0,-22} (pid {1})" -f $prop.Name, $prop.Value)
        }
    }
    Remove-Item $PidFile -Force
}

# Fallback: anything still listening on CoverWise ports that is a python/node process.
$ports = @($Services.Port) + 5173
foreach ($port in $ports) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -in 'python', 'node') {
            Stop-Tree $proc.Id
            Write-Host "stopped leftover $($proc.ProcessName) on :$port (pid $($proc.Id))"
        }
    }
}
Write-Host "All CoverWise processes stopped." -ForegroundColor Green
