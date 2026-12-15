<#
.SYNOPSIS
  Installs a new version of the application on the production server.
.DESCRIPTION
  1. Backs up (stops if the backup fails)    4. Applies database changes (owner role)
  2. Stops the web service                    5. Collects static files and runs Django's deploy checks
  3. Installs the new code and packages       6. Starts the web service and checks it answers
  The previous code is kept in E:\cstore\releases\<timestamp> for a rollback (docs/go-live.md).
  Run as Administrator, from the folder holding the NEW release (a copy of the repository at a tagged version):
    powershell -ExecutionPolicy Bypass -File deploy\windows\update.ps1 -NewRelease D:\incoming\channel-one-store-v1.0.1
#>
param(
    [Parameter(Mandatory = $true)][string]$NewRelease,
    [string]$AppDir = "E:\cstore\app",
    [string]$ReleasesDir = "E:\cstore\releases",
    [string]$Service = "cstore-web",
    # Server without internet: a folder of wheels made on another PC with
    #   pip download -r requirements\prod.txt -d wheels --platform win_amd64 --only-binary=:all: --python-version 3.13
    [string]$Wheels = ""
)
$ErrorActionPreference = "Stop"
$py = Join-Path $AppDir ".venv\Scripts\python.exe"
function Invoke-Manage([string[]]$a, [switch]$Owner) {
    if ($Owner) { $env:USE_OWNER_DB = "1" } else { Remove-Item Env:\USE_OWNER_DB -ErrorAction SilentlyContinue }
    Push-Location $AppDir
    try { & $py manage.py @a; if ($LASTEXITCODE -ne 0) { throw "manage.py $($a -join ' ') failed" } }
    finally { Pop-Location; Remove-Item Env:\USE_OWNER_DB -ErrorAction SilentlyContinue }
}
$env:DJANGO_SETTINGS_MODULE = "config.settings.prod"
if (-not (Test-Path (Join-Path $NewRelease "manage.py"))) { throw "$NewRelease does not look like a release folder (no manage.py)." }

Write-Host "1/6 Backup before update"
Invoke-Manage @("backup")

Write-Host "2/6 Stopping $Service"
Stop-Service $Service

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$keep = Join-Path $ReleasesDir $stamp
Write-Host "3/6 Keeping the current code in $keep and copying the new release"
New-Item -ItemType Directory -Force $keep | Out-Null
robocopy $AppDir $keep /E /XD .venv __pycache__ /NFL /NDL /NJH /NJS | Out-Null
# Copy the new code; never overwrite .env, the virtual environment or local data.
robocopy $NewRelease $AppDir /E /XD .git .venv __pycache__ private_media staticfiles /XF .env /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying the new release failed (robocopy $LASTEXITCODE). The old code is in $keep." }
$pipArgs = @("-m", "pip", "install", "--quiet", "-r", (Join-Path $AppDir "requirements\prod.txt"))
if ($Wheels) { $pipArgs += @("--no-index", "--find-links", $Wheels) }
& $py @pipArgs
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "4/6 Database changes"
Invoke-Manage @("migrate", "--noinput") -Owner

Write-Host "5/6 Static files and deploy checks"
Invoke-Manage @("collectstatic", "--noinput", "--clear")
Invoke-Manage @("check", "--deploy", "--fail-level", "WARNING")

Write-Host "6/6 Starting $Service"
Start-Service $Service
Start-Sleep -Seconds 3
$r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8001/accounts/login/" -Headers @{ "X-Forwarded-Proto" = "https" } -MaximumRedirection 0
if ($r.StatusCode -ne 200) { throw "The application did not answer correctly (HTTP $($r.StatusCode)). See E:\cstore\logs and docs/go-live.md (rollback)." }
Write-Host "Update finished. Sign in and check the dashboard and System health." -ForegroundColor Green