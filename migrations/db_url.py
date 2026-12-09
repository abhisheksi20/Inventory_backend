"""Database URL for Alembic without loading full application settings."""

from __future__ import annotations

import os
from pathlib import Path

_DEFAULT = "postgresql+asyncpg://vyapaar:vyapaar@localhost:5433/inventory_db"


def _read_env_file(key: str) -> str | None:
    root = Path(__file__).resolve().parents[1]
    env_path = root / ".env"
    if not env_path.is_file():
        return None
    prefix = f"{key}="
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or not stripped.startswith(prefix):
            continue
        value = stripped[len(prefix) :].strip()
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1]
        return value or None
    return None


def get_migration_database_url() -> str:
    for source in (
        os.getenv("ALEMBIC_DATABASE_URL"),
        os.getenv("DATABASE_URL"),
        _read_env_file("ALEMBIC_DATABASE_URL"),
        _read_env_file("DATABASE_URL"),
    ):
        if source:
            return source
    return _DEFAULT