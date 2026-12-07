$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (Test-Path 'logs\processes.json') {
    $records = Get-Content -Raw 'logs\processes.json' | ConvertFrom-Json
    foreach ($record in $records) {
        $process = Get-Process -Id $record.Id -ErrorAction SilentlyContinue
        if ($process -and $process.StartTime.ToUniversalTime() -eq ([datetime]$record.StartTime).ToUniversalTime()) {
            & taskkill.exe /PID $process.Id /T /F | Out-Null
            Write-Output "Stopped $($record.Name)"
        }
    }
}

