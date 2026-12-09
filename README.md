# Inventory backend

Unified Python backend for inventory and billing. The Next.js app lives in the sibling `Inventory_frontend` folder.

## What runs locally

- **Vyapaar API** (`:8000`) — single FastAPI app: `/api/v1/inventory`, `/api/v1/billing`.
- **PostgreSQL 16** (host **5433**), **Redis**, **RabbitMQ** — via `docker compose`.

See **[docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md)** for troubleshooting (migrations, `.env`, Windows).

## Quick start

From **repo root**:

```powershell
.\scripts\setup.ps1
uv run python -m services.main
```

Health: `http://localhost:8000/health`

Frontend (`../Inventory_frontend`): set `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`, then `npm run dev`.

## Dev tenant

With `DEV_AUTH_MODE=true` in root `.env`, the API uses `DEV_TENANT_ID` for every request. Disabled automatically if `ENVIRONMENT=production`.

## Tests

```powershell
uv run ruff check services tests scripts
uv run pytest
```

Integration tests need Docker (Testcontainers).

## Project layout

- `services/bootstrap` — app factory, config, middleware
- `services/inventory`, `services/billing` — bounded contexts
- `migrations/inventory`, `migrations/billing` — Alembic
- `scripts/setup.ps1` — Docker + migrations + seed