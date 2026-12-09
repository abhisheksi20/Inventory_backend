from decimal import Decimal
from uuid import uuid4

import pytest

from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.errors import DomainError


def test_create_command_trims_and_quantizes() -> None:
    command = CreateProductCommand(
        tenant_id=uuid4(),
        name="  Blue Pen  ",
        sku="  SKU-1 ",
        barcode="  ",
        description="",
        category_id=None,
        unit_id=None,
        purchase_price=Decimal("5.5"),
        selling_price=Decimal("12"),
        opening_stock=Decimal("20.0000"),
        low_stock_threshold=Decimal("0"),
        track_inventory=True,
    )
    assert command.name == "Blue Pen"
    assert command.sku == "SKU-1"
    assert command.barcode is None
    assert command.purchase_price == Decimal("5.5000")


def test_create_command_rejects_extra_decimal_places() -> None:
    with pytest.raises(DomainError, match="purchase_price"):
        CreateProductCommand(
            tenant_id=uuid4(),
            name="Pen",
            sku="SKU-1",
            barcode=None,
            description=None,
            category_id=None,
            unit_id=None,
            purchase_price=Decimal("1.23456"),
            selling_price=Decimal("1"),
            opening_stock=Decimal("0"),
            low_stock_threshold=Decimal("0"),
            track_inventory=True,
        )
