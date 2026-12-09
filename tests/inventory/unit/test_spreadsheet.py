from io import BytesIO
from uuid import UUID

from openpyxl import Workbook

from services.inventory.domain.errors import DomainError
from services.inventory.domain.spreadsheet import MAX_ROWS, commands_for_rows, parse_spreadsheet

TENANT = UUID("11111111-1111-1111-1111-111111111111")
CATEGORY = UUID("33333333-3333-3333-3333-333333333302")
UNIT = UUID("22222222-2222-2222-2222-222222222201")


def test_csv_requires_name_and_sku() -> None:
    rows = parse_spreadsheet(
        b"name,sku,selling_price\nPen,SKU-1,12.5\n",
        "products.csv",
    )
    assert rows[0]["sku"] == "SKU-1"
    duplicate_rows = parse_spreadsheet(b"name,sku\nPen,SKU-1\nPencil,SKU-1\n", "products.csv")
    assert len(duplicate_rows) == 2
    try:
        parse_spreadsheet(b"title,code\nPen,SKU-1\n", "products.csv")
    except DomainError as exc:
        assert "name and sku" in exc.message
    else:
        raise AssertionError("missing columns were accepted")


def test_xlsx_row_uses_category_and_unit_names() -> None:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["Name", "SKU", "Category", "Unit", "Track inventory"])
    sheet.append(["Notebook", "SKU-2", "Stationery", "pcs", "no"])
    buffer = BytesIO()
    workbook.save(buffer)
    rows = parse_spreadsheet(buffer.getvalue(), "products.xlsx")
    commands = commands_for_rows(
        TENANT,
        rows,
        {"stationery": CATEGORY},
        {"pcs": UNIT},
    )
    assert commands[0].name == "Notebook"
    assert commands[0].category_id == CATEGORY
    assert commands[0].unit_id == UNIT
    assert commands[0].track_inventory is False


def test_rejects_more_than_max_rows() -> None:
    lines = ["name,sku"] + [f"Item {index},SKU-{index}" for index in range(MAX_ROWS + 1)]
    try:
        parse_spreadsheet("\n".join(lines).encode(), "products.csv")
    except DomainError as exc:
        assert str(MAX_ROWS) in exc.message
    else:
        raise AssertionError("too many rows was accepted")


def test_unknown_category_is_reported_with_its_row() -> None:
    try:
        commands_for_rows(
            TENANT,
            [{"_row": "4", "name": "Pen", "sku": "SKU-3", "category": "Missing"}],
            {},
            {},
        )
    except DomainError as exc:
        assert exc.message == 'row 4: category "Missing" was not found'
    else:
        raise AssertionError("unknown category was accepted")
