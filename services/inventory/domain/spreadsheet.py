from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from uuid import UUID

from openpyxl import load_workbook

from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.errors import DomainError

MAX_SPREADSHEET_BYTES = 5 * 1024 * 1024
MAX_ROWS = 500
_REQUIRED = ("name", "sku")


def parse_spreadsheet(data: bytes, filename: str) -> list[dict[str, str]]:
    if not data:
        raise DomainError("spreadsheet is required")
    if len(data) > MAX_SPREADSHEET_BYTES:
        raise DomainError("spreadsheet must be at most 5 MB")
    if _is_csv(data, filename):
        headers, records = _read_csv(data)
    elif data.startswith(b"PK"):
        headers, records = _read_xlsx(data)
    else:
        raise DomainError("file must be an Excel workbook or CSV")
    return _rows(headers, records)


def commands_for_rows(
    tenant_id: UUID,
    rows: list[dict[str, str]],
    categories: dict[str, UUID],
    units: dict[str, UUID],
) -> list[CreateProductCommand]:
    commands: list[CreateProductCommand] = []
    errors: list[str] = []
    for row in rows:
        try:
            commands.append(_command(tenant_id, row, categories, units))
        except DomainError as exc:
            errors.append(f"row {row.get('_row', '?')}: {exc.message}")
    if errors:
        raise DomainError("; ".join(errors[:8]))
    return commands


def _is_csv(data: bytes, filename: str) -> bool:
    return filename.lower().endswith(".csv") and not data.startswith(b"PK")


def _header(value: object) -> str:
    text = "" if value is None else str(value)
    return text.strip().casefold().replace("-", "_").replace(" ", "_")


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _read_csv(data: bytes) -> tuple[list[str], list[list[str]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DomainError("spreadsheet must be UTF-8") from exc
    table = list(csv.reader(StringIO(text)))
    if not table:
        raise DomainError("spreadsheet has no header row")
    headers = [_header(cell) for cell in table[0]]
    records = [[_cell(cell) for cell in row] for row in table[1:]]
    return headers, records


def _read_xlsx(data: bytes) -> tuple[list[str], list[list[str]]]:
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise DomainError("spreadsheet could not be read") from exc
    try:
        sheet = workbook.worksheets[0]
        iterator = sheet.iter_rows(values_only=True)
        header_row = next(iterator, None)
        if header_row is None:
            raise DomainError("spreadsheet has no header row")
        headers = [_header(cell) for cell in header_row]
        records = [[_cell(cell) for cell in row] for row in iterator]
        return headers, records
    finally:
        workbook.close()


def _rows(headers: list[str], records: list[list[str]]) -> list[dict[str, str]]:
    if any(column not in headers for column in _REQUIRED):
        raise DomainError("spreadsheet must include name and sku columns")
    parsed: list[dict[str, str]] = []
    seen: set[str] = set()
    for offset, values in enumerate(records, start=2):
        if not any(value.strip() for value in values):
            continue
        item = {
            header: values[index].strip()
            for index, header in enumerate(headers)
            if header and index < len(values)
        }
        sku = item.get("sku", "").casefold()
        if sku and sku in seen:
            raise DomainError(f"row {offset}: sku is duplicated in the spreadsheet")
        if sku:
            seen.add(sku)
        item["_row"] = str(offset)
        parsed.append(item)
    if not parsed:
        raise DomainError("spreadsheet has no products")
    if len(parsed) > MAX_ROWS:
        raise DomainError("spreadsheet can have at most 500 products")
    return parsed


def _decimal(row: dict[str, str], field: str) -> Decimal:
    raw = row.get(field, "").strip()
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise DomainError(f"{field} is invalid") from exc


def _flag(row: dict[str, str]) -> bool:
    raw = row.get("track_inventory", "").strip().casefold()
    if raw in {"", "yes", "true", "1"}:
        return True
    if raw in {"no", "false", "0"}:
        return False
    raise DomainError("track_inventory must be yes or no")


def _lookup(label: str, values: dict[str, UUID], field: str) -> UUID | None:
    cleaned = label.strip()
    if not cleaned:
        return None
    found = values.get(cleaned.casefold())
    if found is None:
        raise DomainError(f"{field} was not found")
    return found


def _command(
    tenant_id: UUID,
    row: dict[str, str],
    categories: dict[str, UUID],
    units: dict[str, UUID],
) -> CreateProductCommand:
    return CreateProductCommand(
        tenant_id=tenant_id,
        name=row.get("name", ""),
        sku=row.get("sku", ""),
        barcode=row.get("barcode") or None,
        description=row.get("description") or None,
        note=row.get("note") or None,
        category_id=_lookup(row.get("category", ""), categories, "category"),
        unit_id=_lookup(row.get("unit", ""), units, "unit"),
        purchase_price=_decimal(row, "purchase_price"),
        selling_price=_decimal(row, "selling_price"),
        opening_stock=_decimal(row, "opening_stock"),
        low_stock_threshold=_decimal(row, "low_stock_threshold"),
        track_inventory=_flag(row),
    )
