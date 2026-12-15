# Stops the Waitress and Caddy processes started by start-store.ps1 (only those: by their saved
# ids, plus the python child the virtual-environment launcher starts).
param([switch]$Quiet)
$pids = "E:\zsn\cstore-server\running.pids"
if (Test-Path $pids) {
    foreach ($id in Get-Content $pids) {
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$([int]$id)" -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -in @("python.exe", "caddy.exe") }
        foreach ($c in $children) { Stop-Process -Id $c.ProcessId -Force -Confirm:$false -ErrorAction SilentlyContinue }
        $p = Get-Process -Id ([int]$id) -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -in @("python", "caddy")) { Stop-Process -Id $p.Id -Force -Confirm:$false -ErrorAction SilentlyContinue }
    }
    Remove-Item $pids -Force
    if (-not $Quiet) { Write-Host "Stopped." }
}
elseif (-not $Quiet) { Write-Host "Nothing was running." }
