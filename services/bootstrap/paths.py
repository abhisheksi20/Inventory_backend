from __future__ import annotations

from pathlib import Path

# services/bootstrap/paths.py → repo root (Inventory_backend)
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"