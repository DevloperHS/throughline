# Level C: all 2,556 questions, both systems (PowerShell equivalent of `make eval-full`).
# About 5,112 calls: roughly 10 days of the free quota. Rerun each quota day; finished work replays.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not $env:PYTHONPATH) { $env:PYTHONPATH = "src" }
$py = if ($env:PYTHON) { $env:PYTHON } else { "python" }
& $py -m throughline.eval.runner --mode full --systems graph,vector
exit $LASTEXITCODE
