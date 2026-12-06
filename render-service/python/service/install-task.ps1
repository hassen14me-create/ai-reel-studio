# Registers the scheduled task "ReelV2Service" (starts at your logon, restarts itself if it stops, no time limit) and, if there is none yet, makes the
# shared secret: a random 64-hex-digit User variable REEL_SERVICE_KEY. The secret is never printed; to copy it into n8n:
#   [Environment]::GetEnvironmentVariable('REEL_SERVICE_KEY','User') | Set-Clipboard
# Run it from a normal PowerShell (no administrator needed): powershell -ExecutionPolicy Bypass -File service\install-task.ps1
$ErrorActionPreference = 'Stop'
$name = 'ReelV2Service'
if (-not [Environment]::GetEnvironmentVariable('REEL_SERVICE_KEY', 'User')) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [Environment]::SetEnvironmentVariable('REEL_SERVICE_KEY', (($bytes | ForEach-Object { $_.ToString('x2') }) -join ''), 'User')
    Write-Output 'Made the shared secret (User variable REEL_SERVICE_KEY). It is not shown; see the comment at the top of this script to copy it.'
}
$launcher = (Resolve-Path (Join-Path $PSScriptRoot 'launcher.ps1')).Path
$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`""
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $name -Confirm:$false }
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description 'Reel Studio v2: the video engine as a local HTTP service for n8n (127.0.0.1 only).' | Out-Null
Write-Output "Registered the task $name. Start it now: Start-ScheduledTask -TaskName $name"
