param([int]$Port = 8001)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run python -m venv .venv and install requirements first.' }
$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) { throw "Port $Port is already in use. Stop the previous instance first." }
New-Item -ItemType Directory -Force -Path 'logs' | Out-Null
$env:ANALYZER_MODE = 'image'
& $python manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw 'Migrations failed' }
& $python manage.py seed_workspace
if ($LASTEXITCODE -ne 0) { throw 'Seeding failed' }
$analyzerPort = $Port + 10
$env:ANALYZER_URL = "http://127.0.0.1:$analyzerPort"
$records = @()
foreach ($service in @(
    @{Name='analyzer'; Args=@('-m','uvicorn','image_analyzer:app','--host','127.0.0.1','--port',"$analyzerPort")},
    @{Name='api'; Args=@('-m','waitress',"--listen=127.0.0.1:$Port",'--threads=4','config.wsgi:application')},
    @{Name='worker'; Args=@('manage.py','worker')}
)) {
    $process = Start-Process -FilePath $python -ArgumentList $service.Args -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput "logs\$($service.Name).out.log" -RedirectStandardError "logs\$($service.Name).err.log" -PassThru
    $records += @{Name=$service.Name; Id=$process.Id; StartTime=$process.StartTime.ToUniversalTime().ToString('o')}
}
$records | ConvertTo-Json | Set-Content 'logs\processes.json'
Write-Output "Started at http://127.0.0.1:$Port — reviewer / demo-review-2026. Stop with .\stop.ps1"

