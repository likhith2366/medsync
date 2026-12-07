param([switch]$Observability, [switch]$Basic)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path '.env')) { throw 'Run setup.ps1 first to generate local secrets and build the applications.' }
    docker info --format '{{.ServerVersion}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and retry.' }
    $env:VIEWER_SOURCE = if (Test-Path '../../digital-pathology-viewer') { '../../digital-pathology-viewer' } else { '../../SlideFlow' }
    $composeArgs=@('compose','-f','compose.integration.yaml')
    if (-not $Basic) { $composeArgs+=@('-f','compose.scale.yaml') }
    if ($Observability) { $composeArgs+=@('-f','compose.observability.yaml') }
    & docker @composeArgs up -d --wait --wait-timeout 180
    if ($LASTEXITCODE -ne 0) { throw 'A service failed to start. Inspect docker compose logs.' }
    Write-Output 'MedSync: http://127.0.0.1:8001 | SlideFlow: http://127.0.0.1:8002'
    Write-Output 'Demo users: reviewer, observer, admin. Password: demo-review-2026'
    if ($Observability) { Write-Output 'Grafana: http://127.0.0.1:3000/d/pathology-lab | Prometheus: http://127.0.0.1:9090' }
} finally { Pop-Location }
