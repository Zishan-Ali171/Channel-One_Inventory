# Runs the nightly integrity checks (audit hash chain + stock reconciliation).
# Results are stored and shown to the Super Admin on the dashboard and on System health.
# Schedule it with Windows Task Scheduler; see docs/operations.md.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
& "$root\.venv\Scripts\python.exe" manage.py nightly_checks
exit $LASTEXITCODE
