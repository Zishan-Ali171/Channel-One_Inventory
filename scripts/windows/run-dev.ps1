# Start the development server on http://localhost:8000
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Push-Location $root
try { & .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 }
finally { Pop-Location }
