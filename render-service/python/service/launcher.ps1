# Starts the engine service (python -m studio.service.run) and keeps one copy only: a second launcher finds the named mutex taken and exits
# with code 3. When this script ends for any reason (the task is stopped, Ctrl+C, the service dies), its child process and the child's children
# (the render's Node and Python workers) are stopped too. Logs: render-service/data/service/logs/service-<date>.out.log / .err.log.
# Environment: REEL_SERVICE_KEY (required) and GROQ_API_KEY are read from the Windows User variables when the process does not have them
# (a scheduled task usually has them already); neither is printed or logged.
$ErrorActionPreference = 'Stop'
$py     = Join-Path $PSScriptRoot '..'
$svcDir = (Resolve-Path (Join-Path $py '..')).Path
$python = if ($env:STUDIO_PYTHON) { $env:STUDIO_PYTHON } else { Join-Path $HOME '.venvs\storyboard\Scripts\python.exe' }

$mutex = New-Object System.Threading.Mutex($false, 'Local\ReelStudioV2Service')
if (-not $mutex.WaitOne(0)) { Write-Output 'The Reel Studio v2 service is already running (another launcher holds the lock). Not starting a second copy.'; exit 3 }
$child = $null
try {
    foreach ($n in 'REEL_SERVICE_KEY', 'GROQ_API_KEY') {
        if (-not [Environment]::GetEnvironmentVariable($n, 'Process')) {
            $v = [Environment]::GetEnvironmentVariable($n, 'User')
            if ($v) { [Environment]::SetEnvironmentVariable($n, $v, 'Process') }
        }
    }
    if (-not $env:REEL_SERVICE_KEY) { Write-Output 'REEL_SERVICE_KEY is not set: run service\install-task.ps1 (it makes one), or set the User variable.'; exit 2 }
    if (-not (Test-Path $python)) { Write-Output "Python not found at $python (set STUDIO_PYTHON)."; exit 2 }
    $logs = Join-Path $svcDir 'data\service\logs'
    New-Item -ItemType Directory -Force $logs | Out-Null
    $day = Get-Date -Format 'yyyyMMdd'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:REEL_PARENT_PID = $PID        # the service stops itself if this launcher is killed without cleaning up
    $child = Start-Process -FilePath $python -ArgumentList '-m', 'studio.service.run' -WorkingDirectory (Resolve-Path $py).Path -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logs "service-$day.out.log") -RedirectStandardError (Join-Path $logs "service-$day.err.log")
    $child.WaitForExit()
    exit $child.ExitCode
}
finally {
    if ($child -and -not $child.HasExited) { & taskkill.exe /PID $child.Id /T /F | Out-Null }
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
