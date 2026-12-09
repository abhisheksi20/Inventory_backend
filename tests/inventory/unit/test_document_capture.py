from decimal import Decimal
from uuid import UUID

from services.inventory.domain.document_capture import (
    CatalogName,
    match_catalog,
    parse_document_text,
    suggest_sku,
)


def test_bill_lines_keep_quantity_and_rate() -> None:
    text = """
    Tax Invoice
    1. Blue Pen 10 5.00 50.00
    A5 Notebook | 4 | 20 | 80
    Total 130.00
    """
    rows = parse_document_text(text)
    assert [(row.name, row.quantity, row.purchase_price) for row in rows] == [
        ("Blue Pen", Decimal("10.0000"), Decimal("5.0000")),
        ("A5 Notebook", Decimal("4.0000"), Decimal("20.0000")),
    ]


def test_single_number_is_a_quantity() -> None:
    rows = parse_document_text("Cotton Shirt 8\n")
    assert rows[0].name == "Cotton Shirt"
    assert rows[0].quantity == Decimal("8.0000")
    assert rows[0].purchase_price is None


def test_exact_name_matches_one_catalog_product() -> None:
    pen = CatalogName(UUID("44444444-4444-4444-4444-444444444401"), "Blue Pen", "SKU-PEN")
    other = CatalogName(UUID("44444444-4444-4444-4444-444444444402"), "Blue Pencil", "SKU-PENCIL")
    assert match_catalog("blue pen", [pen, other]) == pen
    assert match_catalog("Marker", [pen, other]) is None


def test_suggested_sku_avoids_codes_already_used() -> None:
    assert suggest_sku("Blue Pen", set()) == "BLUE-PEN"
    assert suggest_sku("Blue Pen", {"BLUE-PEN"}) == "BLUE-PEN-2"
