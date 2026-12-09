# Local setup (Windows)

Run everything from the **repo root** (`Inventory_backend`), not from `migrations/...`.

## First time

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker Desktop.

```powershell
cd C:\Users\singh\OneDrive\Documents\Inventory_backend
.\scripts\setup.ps1
uv run python -m services.main
```

`setup.ps1` creates `.env`, starts Compose, runs `uv sync`, both Alembic histories, and `seed_dev.py`.

## Manual steps (same as setup.ps1)

```powershell
Copy-Item .env.example .env
docker compose up -d
uv sync --all-groups
uv run alembic -c migrations/inventory/alembic.ini upgrade head
uv run alembic -c migrations/billing/alembic.ini upgrade head
uv run python scripts/seed_dev.py
uv run python -m services.main
```

API health: [http://localhost:8000/health](http://localhost:8000/health)

## Configuration

- **`.env` lives only at the repo root.** The app loads it from there no matter which folder you run commands in.
- Required for the API: `INTERNAL_SERVICE_TOKEN`, and with `DEV_AUTH_MODE=true` also `DEV_TENANT_ID`.
- `DATABASE_URL` defaults to `postgresql+asyncpg://vyapaar:vyapaar@localhost:5433/inventory_db` if unset.

## Migrations

- Inventory schema: `migrations/inventory`
- Billing schema: `migrations/billing` (separate Alembic version table, same `inventory_db`)
- Alembic reads the DB URL from `ALEMBIC_DATABASE_URL`, then `DATABASE_URL` (environment or root `.env`), then the default URL above. It does **not** need `INTERNAL_SERVICE_TOKEN`.
- Always pass `-c migrations/.../alembic.ini` from the **repo root** (see commands above). Do not rely on `cd migrations\inventory` unless you know Alembic’s `%(here)s` layout.

## Common errors

| Symptom | Fix |
|--------|-----|
| `Can't find Python file env.py` | Run Alembic from repo root with `-c migrations/inventory/alembic.ini` (or billing). |
| `internal_service_token Field required` | Create root `.env` from `.env.example` (fixed for migrations via `migrations/db_url.py`; API still needs token in `.env`). |
| `DEV_TENANT_ID is required` (seed) | Root `.env` with `DEV_TENANT_ID=...` (seed uses `get_settings()`). |
| Connection refused on 5433 | `docker compose up -d` and wait for Postgres healthy. |
| Import worker warnings | RabbitMQ must be up; API still serves HTTP if the queue is down. |

## After git pull

If new files appear under `migrations/**/versions/`:

```powershell
uv run alembic -c migrations/inventory/alembic.ini upgrade head
uv run alembic -c migrations/billing/alembic.ini upgrade head
```