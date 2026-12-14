<#
.SYNOPSIS
  One-time development database setup for the Channel One Technical Store.

.DESCRIPTION
  Creates two PostgreSQL roles and the development database, then writes .env:
    cstore_owner  - owns the schema; used for migrations and tests
    cstore_app    - limited role the web application uses day to day
  It asks once for the PostgreSQL "postgres" administrator password (the one
  you chose when installing PostgreSQL). That password is kept in memory for
  this script only and is not saved anywhere.

  Run from the project folder:
    powershell -ExecutionPolicy Bypass -File scripts\windows\setup-db.ps1
#>
param(
    [string]$PgBin = "C:\Program Files\PostgreSQL\17\bin",
    [string]$DbName = "cstore_dev",
    [string]$PgHost = "localhost",
    [int]$Port = 5432
)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$envFile = Join-Path $root ".env"
$psql = Join-Path $PgBin "psql.exe"

if (-not (Test-Path $psql)) { throw "psql.exe not found in '$PgBin'. Is PostgreSQL 17 installed? Use -PgBin to point to its bin folder." }
if (Test-Path $envFile) { throw ".env already exists. Delete or rename it first if you really want to recreate the database roles." }

function New-Secret([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    ($b | ForEach-Object { $_.ToString("x2") }) -join ""
}
$ownerPw = New-Secret 24
$appPw = New-Secret 24
$secretKey = New-Secret 40

$secure = Read-Host -AsSecureString "PostgreSQL 'postgres' administrator password"
$plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))

$sql = @"
\set ON_ERROR_STOP on
DO `$`$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cstore_owner') THEN
    CREATE ROLE cstore_owner LOGIN CREATEDB PASSWORD '$ownerPw';
  ELSE
    ALTER ROLE cstore_owner LOGIN CREATEDB PASSWORD '$ownerPw';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cstore_app') THEN
    CREATE ROLE cstore_app LOGIN PASSWORD '$appPw';
  ELSE
    ALTER ROLE cstore_app LOGIN PASSWORD '$appPw';
  END IF;
END `$`$;
SELECT 'CREATE DATABASE $DbName OWNER cstore_owner ENCODING ''UTF8'' TEMPLATE template0'
  WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '$DbName') \gexec
\connect $DbName
ALTER SCHEMA public OWNER TO cstore_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO cstore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cstore_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO cstore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cstore_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO cstore_app;
"@

$tmp = [System.IO.Path]::GetTempFileName()
try {
    Set-Content -Path $tmp -Value $sql -Encoding ascii
    $env:PGPASSWORD = $plain
    & $psql -h $PgHost -p $Port -U postgres -d postgres -X -q -f $tmp
    if ($LASTEXITCODE -ne 0) { throw "psql failed (exit $LASTEXITCODE). Check the postgres password and that the PostgreSQL service is running." }
}
finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    $plain = $null
}

$envText = @"
DJANGO_SETTINGS_MODULE=config.settings.dev
SECRET_KEY=$secretKey
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgres://cstore_app:$appPw@${PgHost}:$Port/$DbName
DATABASE_OWNER_URL=postgres://cstore_owner:$ownerPw@${PgHost}:$Port/$DbName
APP_DB_ROLE=cstore_app
TIME_ZONE=Asia/Dhaka
SESSION_IDLE_MINUTES=30
SESSION_ABSOLUTE_HOURS=12
LOGIN_MAX_FAILURES=5
LOGIN_LOCKOUT_MINUTES=15
ORG_NAME=ONE Entertainment Limited
APP_TITLE=Channel One - Technical Store
"@
# UTF-8 without a byte-order mark (Windows PowerShell 5.1 adds one with -Encoding utf8).
[System.IO.File]::WriteAllText($envFile, $envText, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Done. Database '$DbName' and roles created; settings written to .env (git-ignored)." -ForegroundColor Green
Write-Host "Next: scripts\windows\migrate.ps1, then: .venv\Scripts\python manage.py create_superadmin"
