# Run as Administrator (once). Registers a Windows scheduled task that starts the store
# system (start-store.ps1) every time this PC boots, before anyone signs in.
#  - runs as SYSTEM (can read server.env, which is limited to this user, Administrators, SYSTEM)
#  - waits 90 seconds after boot so PostgreSQL and the network are up
#  - tries again up to 3 times, 5 minutes apart, if the start fails
# Remove with:  Unregister-ScheduledTask -TaskName "Channel One Store - start" -Confirm:$false
$ErrorActionPreference = "Stop"
$log = "E:\zsn\cstore-server\logs\autostart-install.log"
try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument '-NoProfile -ExecutionPolicy Bypass -File "E:\zsn\cstore-server\start-store.ps1"' `
        -WorkingDirectory "E:\zsn\cstore-server"
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = "PT90S"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName "Channel One Store - start" -Description "Starts the Channel One Technical Store (Waitress + Caddy) at boot" `
        -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    "OK $(Get-Date -Format s): task 'Channel One Store - start' registered (at startup, 90 s delay, SYSTEM)" | Set-Content $log
}
catch { "FAILED $(Get-Date -Format s): $($_.Exception.Message)" | Set-Content $log }
