# Run the automated test suite (uses a throw-away database "test_cstore").
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Push-Location $root
try { & .\.venv\Scripts\python.exe -m pytest @args; exit $LASTEXITCODE }
finally { Pop-Location }
