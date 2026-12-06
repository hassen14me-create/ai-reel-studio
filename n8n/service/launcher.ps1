# Starts n8n (node ...\n8n\bin\n8n start) and keeps one copy only: a second launcher finds the named mutex taken and exits with code 3, and so does one that finds
# the n8n port already listened on (an n8n started by hand in a window). When this script ends for any reason, n8n and its task runner stop too: the child
# lives in a Windows job object that kills everything in it when the launcher's handle closes, so even a launcher that is killed hard takes n8n with it.
# When n8n itself stops with an error code (it was seen to end with 0xC000013A, "Ctrl+C", with nobody at the keyboard, and the task scheduler did not start it again),
# the launcher starts it again after 5 seconds, up to 5 starts in 10 minutes; a clean exit (code 0) ends the launcher. Stop-ScheduledTask stops it for good.
# Logs: ~\.n8n\launcher-logs\n8n-<date>-<time>.out.log / .err.log (one pair for each start).
# The Telegram webhook guard (webhook-guard.mjs) is started with every start of n8n: it waits for n8n, checks Telegram's getWebhookInfo, and checks again every hour (it resets the
# webhook and tells Hassan if it is wrong). It needs the bot token from the file ~\.rs-telegram-token (see the guard's header); logs: webhook-guard-<date>-<time>.out.log.
# Environment: n8n's settings are the Windows User variables N8N_* (host, port, protocol, N8N_RESTRICT_FILE_ACCESS_TO, ...), WEBHOOK_URL, GENERIC_TIMEZONE and the
# DB_*, EXECUTIONS_*, NODES_*, NODE_FUNCTION_* families. They are read from the User scope on every start of the launcher (a change takes effect at the next start of
# the task, no new logon needed). N8N_API_KEY and N8N_URL are Claude's, not n8n's, and are not passed on. Nothing is printed or logged.
$ErrorActionPreference = 'Stop'
$node = if ($env:N8N_NODE) { $env:N8N_NODE } else { Join-Path $env:ProgramFiles 'nodejs\node.exe' }
$bin  = if ($env:N8N_BIN)  { $env:N8N_BIN }  else { Join-Path $env:APPDATA 'npm\node_modules\n8n\bin\n8n' }

$mutex = New-Object System.Threading.Mutex($false, 'Local\ReelStudioV2N8n')
if (-not $mutex.WaitOne(0)) { Write-Output 'n8n is already running (another launcher holds the lock). Not starting a second copy.'; exit 3 }
$child = $null
try {
    $user = [Environment]::GetEnvironmentVariables('User')
    foreach ($k in $user.Keys) {
        if ($k -match '^(N8N_.+|WEBHOOK_URL|GENERIC_TIMEZONE|TZ|DB_.+|EXECUTIONS_.+|NODES_.+|NODE_FUNCTION_.+)$' -and $k -notin 'N8N_API_KEY', 'N8N_URL') {
            [Environment]::SetEnvironmentVariable($k, [string]$user[$k], 'Process')
        }
    }
    if (-not (Test-Path $node)) { Write-Output "node not found at $node (set N8N_NODE)."; exit 2 }
    if (-not (Test-Path $bin))  { Write-Output "n8n not found at $bin (npm install -g n8n, or set N8N_BIN)."; exit 2 }
    $port = if ($env:N8N_PORT) { [int]$env:N8N_PORT } else { 5678 }
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { Write-Output "Port $port is already in use (an n8n started by hand?). Not starting a second copy."; exit 3 }

    $logs = Join-Path $HOME '.n8n\launcher-logs'
    New-Item -ItemType Directory -Force $logs | Out-Null

    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ReelJob {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr attrs, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int infoClass, IntPtr info, uint size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [StructLayout(LayoutKind.Sequential)] struct Basic { public long PerProcessUserTimeLimit; public long PerJobUserTimeLimit; public uint LimitFlags; public UIntPtr MinimumWorkingSetSize; public UIntPtr MaximumWorkingSetSize; public uint ActiveProcessLimit; public UIntPtr Affinity; public uint PriorityClass; public uint SchedulingClass; }
    [StructLayout(LayoutKind.Sequential)] struct IoCounters { public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes; }
    [StructLayout(LayoutKind.Sequential)] struct Extended { public Basic BasicLimitInformation; public IoCounters IoInfo; public UIntPtr ProcessMemoryLimit; public UIntPtr JobMemoryLimit; public UIntPtr PeakProcessMemoryUsed; public UIntPtr PeakJobMemoryUsed; }
    static IntPtr job = IntPtr.Zero;      // never closed by hand: it closes when this process ends, and that kills the job
    public static bool Attach(IntPtr process) {
        if (job == IntPtr.Zero) {
            job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero) return false;
            Extended info = new Extended();
            info.BasicLimitInformation.LimitFlags = 0x2000;      // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            int size = Marshal.SizeOf(typeof(Extended));
            IntPtr p = Marshal.AllocHGlobal(size);
            try { Marshal.StructureToPtr(info, p, false); if (!SetInformationJobObject(job, 9, p, (uint)size)) return false; }
            finally { Marshal.FreeHGlobal(p); }
        }
        return AssignProcessToJobObject(job, process);
    }
}
'@

    $guardJs = Join-Path $PSScriptRoot 'webhook-guard.mjs'
    $guard = $null
    function Start-Guard($stamp) {
        # (N8N_API_KEY and N8N_URL are for the guard only: they are set for the moment it starts and removed again, n8n never gets them)
        $env:N8N_API_KEY = [string]$user['N8N_API_KEY']; $env:N8N_URL = [string]$user['N8N_URL']
        try {
            return Start-Process -FilePath $node -ArgumentList ('"{0}" --loop 60' -f $guardJs) -WindowStyle Hidden -PassThru `
                -RedirectStandardOutput (Join-Path $logs "webhook-guard-$stamp.out.log") -RedirectStandardError (Join-Path $logs "webhook-guard-$stamp.err.log")
        } finally { Remove-Item Env:N8N_API_KEY, Env:N8N_URL -ErrorAction SilentlyContinue }
    }

    $starts = New-Object System.Collections.Generic.List[datetime]
    while ($true) {
        $now = Get-Date
        $starts.Add($now)
        while ($starts.Count -gt 0 -and $starts[0] -lt $now.AddMinutes(-10)) { $starts.RemoveAt(0) }
        if ($starts.Count -gt 5) { Write-Output 'n8n stopped 5 times in 10 minutes: not starting it again.'; exit 1 }
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        if ($guard -and -not $guard.HasExited) { & taskkill.exe /PID $guard.Id /T /F | Out-Null }
        $guard = Start-Guard $stamp
        $child = Start-Process -FilePath $node -ArgumentList ('"{0}" start' -f $bin) -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $logs "n8n-$stamp.out.log") -RedirectStandardError (Join-Path $logs "n8n-$stamp.err.log")
        [void]$child.Handle                      # keeps the handle (and so the exit code) available
        if (-not [ReelJob]::Attach($child.Handle)) { Write-Output 'Warning: could not put n8n in a job object; it will still be stopped when this script ends normally.' }
        $child.WaitForExit()
        $code = $child.ExitCode
        if ($code -eq 0) { exit 0 }
        Write-Output ('n8n stopped with code 0x{0:X} at {1}; starting it again in 5 seconds.' -f $code, (Get-Date -Format 'HH:mm:ss'))
        & taskkill.exe /PID $child.Id /T /F | Out-Null                  # whatever is left of it
        for ($i = 0; $i -lt 15 -and (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue); $i++) { Start-Sleep -Seconds 2 }   # until its port is free
        Start-Sleep -Seconds 5
    }
}
finally {
    if ($guard -and -not $guard.HasExited) { & taskkill.exe /PID $guard.Id /T /F | Out-Null }
    if ($child -and -not $child.HasExited) { & taskkill.exe /PID $child.Id /T /F | Out-Null }
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
