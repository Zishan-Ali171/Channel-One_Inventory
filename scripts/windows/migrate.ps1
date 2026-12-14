# Apply database migrations as the schema owner role.
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Push-Location $root
try {
    $env:USE_OWNER_DB = "1"
    & .\.venv\Scripts\python.exe manage.py migrate @args
    if ($LASTEXITCODE -ne 0) { throw "migrate failed" }
}
finally {
    Remove-Item Env:\USE_OWNER_DB -ErrorAction SilentlyContinue
    Pop-Location
}
