$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path '.env')) {
        function New-Secret { $bytes=New-Object byte[] 32;[Security.Cryptography.RandomNumberGenerator]::Fill($bytes);return [Convert]::ToHexString($bytes).ToLower() }
        @("INTEGRATION_TOKEN=$((New-Secret).Substring(0,40))","DJANGO_SECRET=$(New-Secret)","CALLBACK_SECRET=$(New-Secret)","METRICS_TOKEN=$(New-Secret)","S3_ACCESS_KEY=local-storage","S3_SECRET_KEY=$(New-Secret)","POSTGRES_PASSWORD=$(New-Secret)") | Set-Content .env
    }
    New-Item -ItemType Directory -Force .local-secrets | Out-Null
    $token=(Get-Content .env | Where-Object { $_.StartsWith('METRICS_TOKEN=') }).Substring(14)
    Set-Content .local-secrets/metrics.token -Value $token -NoNewline
    $viewerPath = if (Test-Path '../../digital-pathology-viewer') { '../../digital-pathology-viewer' } else { '../../SlideFlow' }
    $env:VIEWER_SOURCE=$viewerPath
    Push-Location (Join-Path $viewerPath 'frontend')
    try { npm.cmd ci; if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' };npm.cmd run build;if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' } } finally { Pop-Location }
    docker compose -f compose.integration.yaml build
    if ($LASTEXITCODE -ne 0) { throw 'Docker build failed' }
    Write-Output 'Setup complete. Run .\start-all.ps1 -Observability'
} finally { Pop-Location }
