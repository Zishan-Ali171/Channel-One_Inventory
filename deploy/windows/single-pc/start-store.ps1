<#
  Starts the Channel One Technical Store for the office network on this PC (the store PC):
    Waitress (the app, production settings) on 127.0.0.1:8001 - not reachable from other PCs
    Caddy (HTTPS, internal certificate) on 192.168.10.50 ports 80/443
  Database: the UAT copy (cstore_uat). To switch to the real database later, change the
  database name in server.env (see docs/go-live.md) and run this script again.
  Run:   powershell -ExecutionPolicy Bypass -File E:\zsn\cstore-server\start-store.ps1
  Stop:  powershell -ExecutionPolicy Bypass -File E:\zsn\cstore-server\stop-store.ps1
#>
$ErrorActionPreference = "Stop"
$srv = "E:\zsn\cstore-server"
$app = "E:\zsn\channel-one-store"

& "$srv\stop-store.ps1" -Quiet

# Settings for this server: server.env (not in git, holds the secret key and database passwords).
foreach ($line in Get-Content "$srv\server.env") {
    if ($line -match '^\s*([A-Z_]+)=(.*)$') { Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2] }
}
Remove-Item Env:\USE_OWNER_DB -ErrorAction SilentlyContinue

Push-Location $app
try {
    & .\.venv\Scripts\python.exe manage.py collectstatic --noinput --clear -v 0
    if ($LASTEXITCODE -ne 0) { throw "collectstatic failed" }
    & .\.venv\Scripts\python.exe manage.py check --deploy --fail-level WARNING
    if ($LASTEXITCODE -ne 0) { throw "Django deploy checks failed" }
}
finally { Pop-Location }

$web = Start-Process -FilePath "$app\.venv\Scripts\python.exe" -WorkingDirectory $app -WindowStyle Hidden -PassThru `
    -RedirectStandardError "$srv\logs\web.log" -RedirectStandardOutput "$srv\logs\web-out.log" `
    -ArgumentList '-m', 'waitress', '--listen=127.0.0.1:8001', '--threads=8', '--trusted-proxy=127.0.0.1',
    '--trusted-proxy-headers="x-forwarded-for x-forwarded-proto"', '--clear-untrusted-proxy-headers', 'config.wsgi:application'

$env:XDG_DATA_HOME = "$srv\caddy\data"
$env:XDG_CONFIG_HOME = "$srv\caddy\config"
$proxy = Start-Process -FilePath "$srv\caddy\caddy.exe" -WorkingDirectory "$srv\caddy" -WindowStyle Hidden -PassThru `
    -RedirectStandardError "$srv\logs\caddy.log" -RedirectStandardOutput "$srv\logs\caddy-out.log" `
    -ArgumentList 'run', '--config', "$srv\Caddyfile", '--adapter', 'caddyfile'

"$($web.Id)`n$($proxy.Id)" | Set-Content "$srv\running.pids"
Start-Sleep -Seconds 4
foreach ($p in @($web, $proxy)) { if ($p.HasExited) { throw "A process stopped at once; see $srv\logs" } }
Write-Host "Running: https://192.168.10.50  (web pid $($web.Id), proxy pid $($proxy.Id))" -ForegroundColor Green
