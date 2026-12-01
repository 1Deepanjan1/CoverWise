# Health/monitoring view of all CoverWise processes. Use -Watch to refresh every 5 s.
param([switch]$Watch)
. "$PSScriptRoot\common.ps1"

function Show-Status {
    $rows = foreach ($s in $Services) {
        $h = Test-Health $s.Port
        [pscustomobject]@{
            Service  = $s.Name
            Port     = $s.Port
            Status   = if ($h) { $h.status } else { 'DOWN' }
            Database = if ($h -and $h.database) { $h.database } elseif ($h) { '-' } else { '' }
            Docs     = "http://localhost:$($s.Port)/docs"
        }
    }
    $fe = 'DOWN'
    try { Invoke-WebRequest -Uri 'http://localhost:5173' -UseBasicParsing -TimeoutSec 2 | Out-Null; $fe = 'ok' } catch {}
    $rows += [pscustomobject]@{ Service = 'frontend'; Port = 5173; Status = $fe; Database = ''; Docs = 'http://localhost:5173' }
    $rows | Format-Table -AutoSize | Out-String | Write-Host
}

if ($Watch) {
    while ($true) { Clear-Host; Write-Host "CoverWise status  $(Get-Date -Format T)  (Ctrl+C to exit)"; Show-Status; Start-Sleep 5 }
} else { Show-Status }
