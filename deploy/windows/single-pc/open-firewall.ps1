# Run as Administrator (once). Lets office PCs reach the store system on this PC.
#  1. Removes the "Caddy" BLOCK rules Windows created automatically for caddy.exe
#     (only rules whose program is this caddy.exe and whose action is Block).
#  2. Allows TCP 80 and 443 to caddy.exe, only from the office subnet 192.168.10.0/24.
# The app (127.0.0.1:8001) and PostgreSQL stay unreachable from other PCs.
$ErrorActionPreference = "Stop"
$log = "E:\zsn\cstore-server\logs\firewall.log"
$caddy = "E:\zsn\cstore-server\caddy\caddy.exe"
try {
    $blocks = Get-NetFirewallApplicationFilter -Program $caddy -ErrorAction SilentlyContinue | Get-NetFirewallRule |
        Where-Object { $_.Action -eq "Block" }
    foreach ($b in $blocks) { Remove-NetFirewallRule -Name $b.Name }
    Get-NetFirewallRule -DisplayName "Channel One Store - office network" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName "Channel One Store - office network" -Description "HTTPS for the store system (Caddy), office subnet only" `
        -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80, 443 -Program $caddy -RemoteAddress 192.168.10.0/24 -Profile Any | Out-Null
    "OK $(Get-Date -Format s): removed $(@($blocks).Count) Caddy block rule(s); allow rule added (TCP 80,443 from 192.168.10.0/24)" | Set-Content $log
}
catch { "FAILED $(Get-Date -Format s): $($_.Exception.Message)" | Set-Content $log }
