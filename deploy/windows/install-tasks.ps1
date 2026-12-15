<#
.SYNOPSIS
  Registers the two nightly scheduled tasks on the production server:
    02:00  backup         (database + attachments to BACKUP_DIR)
    03:00  nightly checks (audit hash chain + stock reconciliation)
  Both run as the service account, which must have the "Log on as a batch job" right.
  Run once, as Administrator:
    powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1 -AppDir E:\cstore\app -Account .\svc-cstore
  You are asked for the service account password by Windows; it is not stored by this script.
#>
param(
    [string]$AppDir = "E:\cstore\app",
    [string]$Account = ".\svc-cstore",
    [string]$BackupTime = "02:00",
    [string]$ChecksTime = "03:00"
)
$ErrorActionPreference = "Stop"
$python = Join-Path $AppDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Python not found at $python. Is the app installed in $AppDir?" }
$cred = Get-Credential -UserName $Account -Message "Password of the service account (used only to register the tasks)"

function Register-StoreTask($name, $time, $arguments) {
    $action = New-ScheduledTaskAction -Execute $python -Argument "manage.py $arguments" -WorkingDirectory $AppDir
    $trigger = New-ScheduledTaskTrigger -Daily -At $time
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
    $task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Description "Channel One Store: $arguments"
    Register-ScheduledTask -TaskName $name -InputObject $task -User $cred.UserName -Password $cred.GetNetworkCredential().Password -Force | Out-Null
    Write-Host "Registered: $name at $time"
}

# manage.py takes DJANGO_SETTINGS_MODULE (config.settings.prod) from .env.
Register-StoreTask "Channel One Store - nightly backup" $BackupTime "backup --scheduled"
Register-StoreTask "Channel One Store - nightly checks" $ChecksTime "nightly_checks"
Write-Host "Done. Run each task once now from Task Scheduler and check Admin > Backups and System health." -ForegroundColor Green