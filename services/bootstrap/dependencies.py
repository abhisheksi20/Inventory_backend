from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from services.bootstrap.config import Settings
from services.bootstrap.errors import AppError
from services.inventory.application.catalog_api import CatalogApi


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_tenant_id(settings: Annotated[Settings, Depends(get_app_settings)]) -> UUID:
    """Tenant is taken from server configuration until Identity issues a session."""

    if not settings.dev_auth_mode or settings.dev_tenant_id is None:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Authentication is required",
            status_code=401,
        )
    return settings.dev_tenant_id


def get_catalog_api(request: Request) -> CatalogApi:
    return request.app.state.catalog_api