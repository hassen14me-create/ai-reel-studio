# Stops and removes the scheduled task "ReelV2N8n". n8n's data (~\.n8n) and the User variables are left alone.
$name = 'ReelV2N8n'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed the task $name."
} else { Write-Output "There is no task $name." }
