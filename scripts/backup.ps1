# Backup Postgres KtoxzJudge → data/backups/ktoxzjudge-YYYYMMDD-HHmmss.dump
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup.ps1
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackupDir = Join-Path $RepoRoot "data\backups"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = Join-Path $BackupDir "ktoxzjudge-$stamp.dump"

docker exec ktoxzjudge-postgres pg_dump -U ktoxzjudge -d ktoxzjudge -Fc | Set-Content -Path $file -AsByteStream
if ((Get-Item $file).Length -lt 1KB) { throw "Backup qua nho - kiem tra container ktoxzjudge-postgres" }
Write-Host "Da backup: $file"
Write-Host "Phuc hoi: docker exec -i ktoxzjudge-postgres pg_restore -U ktoxzjudge -d ktoxzjudge --clean < <file>"
