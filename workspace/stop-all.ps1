$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try { docker compose -f compose.integration.yaml -f compose.observability.yaml stop } finally { Pop-Location }
