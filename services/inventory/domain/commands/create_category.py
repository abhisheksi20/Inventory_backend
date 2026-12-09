from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from services.inventory.domain.errors import DomainError

_MAX_NAME = 120


@dataclass(frozen=True)
class CreateCategoryCommand:
    tenant_id: UUID
    name: str

    def __post_init__(self) -> None:
        cleaned = self.name.strip()
        if not cleaned:
            raise DomainError("name is required")
        if len(cleaned) > _MAX_NAME:
            raise DomainError(f"name must be at most {_MAX_NAME} characters")
        object.__setattr__(self, "name", cleaned)
