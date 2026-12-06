# Stops and removes the scheduled task "ReelV2Service". The shared secret (User variable REEL_SERVICE_KEY) is left alone.
$name = 'ReelV2Service'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed the task $name."
} else { Write-Output "There is no task $name." }
