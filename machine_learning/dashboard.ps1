param([ValidateSet('start', 'stop', 'restart', 'status', 'logs')][string]$Action = 'status', [int]$Port = 8501)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$stateDir = Join-Path $projectRoot 'runs\dashboard'
$pidFile = Join-Path $stateDir 'windows.pid'
$logFile = Join-Path $stateDir 'windows.log'
$errorFile = Join-Path $stateDir 'windows.error.log'
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null

function Get-DashboardProcess {
    if (-not (Test-Path -LiteralPath $pidFile)) { return $null }
    $processId = 0
    if (-not [int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$processId)) { return $null }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $processId"
    if ($process -and $process.CommandLine -like '*streamlit*' -and $process.CommandLine.Contains((Join-Path $projectRoot 'src\symbol_classifier\dashboard.py'))) { return $process }
    return $null
}

function Stop-Dashboard {
    $process = Get-DashboardProcess
    if ($process) {
        Stop-Process -Id $process.ProcessId
        Remove-Item -LiteralPath $pidFile -Force
        Write-Host 'Dashboard gestopt.'
    } else { Write-Host 'Dashboard draait niet via dit script.' }
}

function Start-Dashboard {
    $process = Get-DashboardProcess
    if ($process) { Write-Host "Dashboard draait al (PID $($process.ProcessId))."; return }
    $listener = [System.Net.Sockets.TcpClient]::new()
    try { $listener.Connect('127.0.0.1', $Port); $portOccupied = $true } catch { $portOccupied = $false } finally { $listener.Dispose() }
    if ($portOccupied) { throw "Poort $Port is al in gebruik. Kies een andere met -Port." }
    if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Windows-omgeving ontbreekt: maak eerst .venv aan en installeer pip install -e .' }
    $dashboardPath = Join-Path $projectRoot 'src\symbol_classifier\dashboard.py'
    $process = Start-Process -FilePath $pythonExe -ArgumentList @('-m', 'streamlit', 'run', ('"' + $dashboardPath + '"'), '--server.headless', 'true', '--server.address', '127.0.0.1', '--server.port', "$Port") -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $logFile -RedirectStandardError $errorFile -PassThru
    Set-Content -LiteralPath $pidFile -Value $process.Id
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($process.HasExited) { throw "Starten mislukt. Zie $errorFile" }
        & $pythonExe -c 'import sys, urllib.request; urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=1).read()' "http://127.0.0.1:$Port/_stcore/health" 2>$null
        if ($LASTEXITCODE -eq 0) { Write-Host "Dashboard gestart: http://localhost:$Port"; return }
        Start-Sleep -Seconds 1
    }
    throw "Dashboard reageert nog niet. Bekijk $errorFile"
}

switch ($Action) {
    start { Start-Dashboard }
    stop { Stop-Dashboard }
    restart { Stop-Dashboard; Start-Dashboard }
    status { $process = Get-DashboardProcess; if ($process) { Write-Host "Dashboard draait (PID $($process.ProcessId))." } else { Write-Host 'Dashboard draait niet via dit script.' } }
    logs { if (Test-Path -LiteralPath $errorFile) { Get-Content -LiteralPath $errorFile -Tail 60 -Wait } else { Write-Host 'Nog geen log beschikbaar.' } }
}
