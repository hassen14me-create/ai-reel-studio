# Registers the scheduled task "ReelV2N8n" (starts at your logon, restarts itself if it stops, no time limit): n8n, kept alive by service\launcher.ps1,
# the same pattern as ReelV2Service. It needs no secret of its own: n8n's settings are the Windows User variables (see the top of launcher.ps1).
# Run it from a normal PowerShell (no administrator needed): powershell -ExecutionPolicy Bypass -File n8n\service\install-task.ps1
# Stop an n8n that was started by hand first (the launcher refuses to start while port 5678 is taken).
$ErrorActionPreference = 'Stop'
$name = 'ReelV2N8n'
$launcher = (Resolve-Path (Join-Path $PSScriptRoot 'launcher.ps1')).Path
$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`""
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $name -Confirm:$false }
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description 'Reel Studio v2: n8n (the RS workflows), kept alive by n8n\service\launcher.ps1.' | Out-Null
Write-Output "Registered the task $name. Start it now: Start-ScheduledTask -TaskName $name"
