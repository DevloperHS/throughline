# Level A: verify only (0 model calls). PowerShell equivalent of `make eval-replay`, for machines
# without make or bash. Run from anywhere: .\benchmark\run_replay.ps1   (-SkipGraph for vector only)
param([switch]$SkipGraph)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not $env:PYTHONPATH) { $env:PYTHONPATH = "src" }
$py = if ($env:PYTHON) { $env:PYTHON } else { "python" }
if (-not (Test-Path ".cache/vector_index/meta.json")) {
    Write-Host "building the vector index (about 7 minutes, 0 LLM calls)"
    & $py -m throughline.eval.systems.vector build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
& $py scripts/verify_replay.py --systems vector
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (-not $SkipGraph) {
    & $py scripts/verify_replay.py --systems graph --backend hydradb --concurrency 2
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
& $py benchmark/check_results.py
exit $LASTEXITCODE
