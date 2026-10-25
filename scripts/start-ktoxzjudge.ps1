# ============================================================================
# KtoxzJudge v2 - Khoi dong toan bo he thong bang mot lenh (Windows)
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-ktoxzjudge.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-ktoxzjudge.ps1 -Stop
# Lam gi:
#   1. docker compose up -d (postgres :5433)
#   2. start backend uvicorn :8084 (ke ca judge worker) - log ra data/logs/
#   3. start web Next :3001 (build san hoac dev)
#   4. doi /api/ready roi mo browser
# ============================================================================
[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$ForceDevWeb,
    [int]$ReadyTimeoutSeconds = 90
)

$ErrorActionPreference = "Stop"
$RepoRoot  = Split-Path -Parent $PSScriptRoot
$Backend   = Join-Path $RepoRoot "backend"
$WebDir    = Join-Path $RepoRoot "web"
$PythonExe = Join-Path $Backend ".venv\Scripts\python.exe"
$LogsDir   = Join-Path $RepoRoot "data\logs"
$ApiUrl    = "http://127.0.0.1:8084"
$WebUrl    = "http://localhost:3001"
$Compose   = Join-Path $RepoRoot "infra\docker-compose.yml"

if ($Stop) {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match "ktoxz" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
        Where-Object { $_.CommandLine -match "ktoxzjudge-web|next start|next dev" -and $_.CommandLine -match $WebDir.Replace('\', '\\') } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "Da dung backend + worker + web."
    exit 0
}

if (-not (Test-Path $PythonExe)) {
    Write-Host "Backend venv chua co — cai dependencies..."
    Push-Location $Backend
    python -m venv .venv
    & "$Backend\.venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
    Pop-Location
}

New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

Write-Host "[1/4] Postgres (compose)..."
docker compose -f $Compose up -d
if ($LASTEXITCODE -ne 0) { throw "Docker compose that bai - kiem tra Docker Desktop dang chay." }
$deadline = (Get-Date).AddSeconds(60)
do {
    Start-Sleep -Seconds 2
    $healthy = (docker inspect --format "{{.State.Health.Status}}" ktoxzjudge-postgres 2>$null)
} while ($healthy -ne "healthy" -and (Get-Date) -lt $deadline)
if ($healthy -ne "healthy") { throw "Postgres chua healthy sau 60s ($healthy)" }

Write-Host "[2/4] Backend API :8084 + judge worker..."
$apiPkg = "ktoxz.main:app"
Start-Process -FilePath $PythonExe -ArgumentList "-m", "uvicorn", $apiPkg, "--host", "127.0.0.1", "--port", "8084" `
    -WorkingDirectory $Backend -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $LogsDir "api.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "api.err.log")
Start-Process -FilePath $PythonExe -ArgumentList "-m", "ktoxz.services.worker" `
    -WorkingDirectory $Backend -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $LogsDir "worker.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "worker.err.log")

Write-Host "[3/4] Doi backend san sang..."
$deadline = (Get-Date).AddSeconds($ReadyTimeoutSeconds)
$ready = $false
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-RestMethod -Uri "$ApiUrl/healthz" -TimeoutSec 2
        if ($resp.status -eq "ok") { $ready = $true; break }
    } catch { Start-Sleep -Milliseconds 800 }
}
if (-not $ready) {
    Write-Host "Backend chua san sang - xem data/logs/api.err.log"
    exit 1
}

Write-Host "[4/4] Web :3001..."
$hasBuild = Test-Path (Join-Path $WebDir ".next\BUILD_ID")
if (-not $hasBuild) {
    Push-Location $WebDir
    npm install --no-audit --no-fund
    npm run build
    Pop-Location
}
Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "cd /d `"$WebDir`" && npm start" -WindowStyle Hidden
Start-Sleep -Seconds 3

Write-Host ""
Write-Host "KtoxzJudge v2 dang chay:"
Write-Host "  Web      : $WebUrl  (admin/admin123! lan dau - doi mat khau ngay)"
Write-Host "  API      : $ApiUrl/healthz"
Write-Host "  Postgres : localhost:5433/ktoxzjudge"
Write-Host "Log: data\logs\"
Start-Process $WebUrl
