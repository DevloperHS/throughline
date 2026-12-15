<#
.SYNOPSIS
  Show the real-HydraDB build live for a few hours through a Cloudflare quick tunnel.

.DESCRIPTION
  Fallback when the hosted copy is not up. Starts the local app (the normal one, on HydraDB, with
  your .env key) on 127.0.0.1 and exposes it through `cloudflared tunnel --url`, which prints a
  temporary https://*.trycloudflare.com address. Nothing is installed or changed on your
  account: if cloudflared is missing the script only prints how to install it.

  Everything the visitor does spends YOUR Gemini free-tier quota and writes to the shared `my`
  and `demo` workspaces, so use it for a short, supervised showing, not as a public site. Stop
  with Ctrl+C: the tunnel and the app are stopped together.

.PARAMETER Port
  Local port for the app (default 8000).
#>
param([int]$Port = 8000)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cf) {
    Write-Host "cloudflared is not installed. Install it first, then run this script again:"
    Write-Host "  winget install --id Cloudflare.cloudflared"
    Write-Host "  (or download it from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)"
    exit 1
}

$py = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
$env:PYTHONPATH = Join-Path $repo "src"

Write-Host "Starting the app on http://127.0.0.1:$Port (HydraDB backend must be running)"
$app = Start-Process -FilePath $py -WorkingDirectory $repo -PassThru -NoNewWindow `
    -ArgumentList @("-m", "uvicorn", "throughline.api.app:app", "--host", "127.0.0.1", "--port", "$Port")
try {
    Start-Sleep -Seconds 4
    Write-Host "Opening the tunnel. Look for the https://...trycloudflare.com line below. Ctrl+C stops everything."
    & $cf.Source tunnel --url "http://127.0.0.1:$Port"
}
finally {
    if ($app -and -not $app.HasExited) { Stop-Process -Id $app.Id -Force }
}
