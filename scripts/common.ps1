# Shared definitions for CoverWise harness scripts (dot-source this file).
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$LogDir = Join-Path $Root 'logs'
$PidFile = Join-Path $LogDir 'pids.json'

# name, port, working directory
$Services = @(
    @{ Name = 'auth-service';         Port = 8001; Dir = 'services\auth-service' },
    @{ Name = 'customer-service';     Port = 8002; Dir = 'services\customer-service' },
    @{ Name = 'catalog-service';      Port = 8003; Dir = 'services\catalog-service' },
    @{ Name = 'quote-service';        Port = 8004; Dir = 'services\quote-service' },
    @{ Name = 'policy-service';       Port = 8005; Dir = 'services\policy-service' },
    @{ Name = 'payment-service';      Port = 8006; Dir = 'services\payment-service' },
    @{ Name = 'claims-service';       Port = 8007; Dir = 'services\claims-service' },
    @{ Name = 'notification-service'; Port = 8008; Dir = 'services\notification-service' },
    @{ Name = 'document-service';     Port = 8009; Dir = 'services\document-service' },
    @{ Name = 'rag-service';          Port = 8010; Dir = 'services\rag-service' },
    @{ Name = 'agent-service';        Port = 8011; Dir = 'services\agent-service' },
    @{ Name = 'api-gateway';          Port = 8000; Dir = 'api-gateway' }
)

function Test-Health([int]$Port) {
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 3
        return $r
    } catch { return $null }
}

function Assert-Venv {
    if (-not (Test-Path $Py)) { throw "Python venv not found. Run scripts\setup.ps1 first." }
}
