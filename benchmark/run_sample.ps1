# Level B: the 200-question seeded sample (PowerShell equivalent of `make eval`).
# Cached answers replay with 0 calls; only the unfinished 32 questions need live quota.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not $env:PYTHONPATH) { $env:PYTHONPATH = "src" }
$py = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $py -m throughline.eval.runner --mode sample --systems graph,vector
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py scripts/check_results.py
exit $LASTEXITCODE
