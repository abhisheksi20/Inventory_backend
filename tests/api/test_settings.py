from uuid import UUID

import pytest
from pydantic import ValidationError

from services.bootstrap.config import Settings

TOKEN = "test-internal-token"
TENANT = UUID("11111111-1111-1111-1111-111111111111")


def test_dev_auth_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            dev_auth_mode=True,
            dev_tenant_id=TENANT,
            internal_service_token=TOKEN,
        )


def test_dev_auth_requires_tenant() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="development",
            dev_auth_mode=True,
            dev_tenant_id=None,
            internal_service_token=TOKEN,
        )
