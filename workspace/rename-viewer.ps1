$ErrorActionPreference='Stop'
$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$source = Join-Path $workspaceRoot 'SlideFlow'
$destination = Join-Path $workspaceRoot 'digital-pathology-viewer'
if (Test-Path -LiteralPath $source) {
    $resolved = (Resolve-Path -LiteralPath $source).Path
    if ((Split-Path $resolved -Parent) -ne $workspaceRoot) { throw 'Unexpected viewer location' }
    if (Test-Path -LiteralPath $destination) { throw 'Destination already exists' }
    # Docker must be closed; do not stop unrelated containers automatically.
    Move-Item -LiteralPath $resolved -Destination $destination
}
if (-not (Test-Path -LiteralPath $destination)) { throw 'Viewer checkout was not found' }
$environmentFile = Join-Path $PSScriptRoot '.env'
$lines = @(Get-Content -LiteralPath $environmentFile | Where-Object { -not $_.StartsWith('VIEWER_SOURCE=') })
$lines += 'VIEWER_SOURCE=../../digital-pathology-viewer'
Set-Content -LiteralPath $environmentFile -Value $lines
$guide = Join-Path $PSScriptRoot 'START_HERE.md'
$content = (Get-Content -LiteralPath $guide -Raw).Replace('../../SlideFlow/README.md','../../digital-pathology-viewer/README.md')
Set-Content -LiteralPath $guide -Value $content
Write-Output 'Viewer folder renamed. Start Docker Desktop, then run start-all.ps1 -Observability.'
