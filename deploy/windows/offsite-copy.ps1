<#
.SYNOPSIS
  Copies the newest successful backup to an external disk for off-site storage.
.DESCRIPTION
  Run weekly by an administrator with the external disk connected, then take the
  disk out of the building. Only the newest backup folder is copied; the copy is
  verified against its MANIFEST.json checksums.
    powershell -ExecutionPolicy Bypass -File deploy\windows\offsite-copy.ps1 -BackupDir E:\cstore-backups -Target F:\cstore-offsite
#>
param(
    [Parameter(Mandatory = $true)][string]$BackupDir,
    [Parameter(Mandatory = $true)][string]$Target,
    [string]$AppDir = "E:\cstore\app"
)
$ErrorActionPreference = "Stop"
$latest = Get-ChildItem $BackupDir -Directory -Filter "backup-*" | Where-Object { Test-Path (Join-Path $_.FullName "MANIFEST.json") } | Sort-Object Name | Select-Object -Last 1
if (-not $latest) { throw "No complete backup found in $BackupDir." }
$dest = Join-Path $Target $latest.Name
robocopy $latest.FullName $dest /E /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copy failed (robocopy $LASTEXITCODE)." }
$env:DJANGO_SETTINGS_MODULE = "config.settings.prod"
Push-Location $AppDir
try { & (Join-Path $AppDir ".venv\Scripts\python.exe") manage.py restore $dest --verify-only; if ($LASTEXITCODE -ne 0) { throw "The copy on $Target failed its checksum check." } }
finally { Pop-Location }
Write-Host "Off-site copy OK: $dest" -ForegroundColor Green