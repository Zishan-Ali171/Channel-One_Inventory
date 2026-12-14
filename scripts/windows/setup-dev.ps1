<#
  Create the Python virtual environment and install development dependencies.
  Run once after cloning:  powershell -ExecutionPolicy Bypass -File scripts\windows\setup-dev.ps1
  Requires Python 3.13 on PATH (python --version).
#>
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Push-Location $root
try {
    if (-not (Test-Path .venv)) { & python -m venv .venv }
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip
    & .\.venv\Scripts\python.exe -m pip install -r requirements\dev.txt
    & .\.venv\Scripts\pre-commit.exe install
    Write-Host "Virtual environment ready. Next: scripts\windows\setup-db.ps1" -ForegroundColor Green
}
finally { Pop-Location }
