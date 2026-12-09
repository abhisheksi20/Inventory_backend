# One-time / fresh-machine setup from the repo root (Inventory_backend).
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}

Write-Host "Checking Docker..."
try {
    docker compose version *> $null
    docker ps *> $null
} catch {
    throw "Docker is not running. Start Docker Desktop, wait until it is ready, then run this script again."
}
if ($LASTEXITCODE -ne 0) {
    throw "Docker is not running. Start Docker Desktop, wait until it is ready, then run this script again."
}

Write-Host "Starting Docker (Postgres, Redis, RabbitMQ)..."
docker compose up -d

$deadline = (Get-Date).AddMinutes(2)
while ((Get-Date) -lt $deadline) {
    $status = docker compose ps --format json 2>$null | ConvertFrom-Json
    $postgres = $status | Where-Object { $_.Service -eq "postgres" -and $_.Health -eq "healthy" }
    if ($postgres) { break }
    Start-Sleep -Seconds 3
}

Write-Host "Installing Python dependencies..."
uv sync --all-groups

Write-Host "Running database migrations..."
uv run alembic -c migrations/inventory/alembic.ini upgrade head
uv run alembic -c migrations/billing/alembic.ini upgrade head

Write-Host "Seeding dev sample products (idempotent)..."
uv run python scripts/seed_dev.py

Write-Host "Setup finished. Start the API with: uv run python -m services.main"