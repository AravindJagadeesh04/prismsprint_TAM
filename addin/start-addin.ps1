# Starts TAM Sizer over HTTPS for the Office add-in (Office only loads task panes from https).
# One-time setup (needs YOUR approval, it installs a local trusted certificate):  npx office-addin-dev-certs install
$ErrorActionPreference = "Stop"
$app   = Split-Path -Parent $PSScriptRoot
$certs = Join-Path $env:USERPROFILE ".office-addin-dev-certs"
$crt, $key = (Join-Path $certs "localhost.crt"), (Join-Path $certs "localhost.key")
if (-not ((Test-Path $crt) -and (Test-Path $key))) {
  Write-Host "No dev certificate found in $certs." -ForegroundColor Yellow
  Write-Host "Run once:  npx office-addin-dev-certs install   (accept the Windows prompt), then run this script again."
  exit 1
}
Set-Location $app
Write-Host "TAM Sizer add-in server: https://localhost:8443  (Ctrl+C to stop)" -ForegroundColor Green
& "$app\.venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8443 --ssl-keyfile $key --ssl-certfile $crt
