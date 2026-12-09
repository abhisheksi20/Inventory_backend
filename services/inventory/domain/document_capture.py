from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import UUID

from services.inventory.domain.errors import DomainError

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_CAPTURE_ROWS = 80
_QUANTUM = Decimal("0.0001")
_NUMBER = re.compile(
    r"(?<![A-Za-z])(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![A-Za-z])"
)
_LEADING_INDEX = re.compile(r"^\d{1,3}[.)]\s+")
_SKIP_NAME = re.compile(
    r"^(?:total|sub\s*total|grand\s*total|gst|cgst|sgst|igst|tax|round\s*off|"
    r"invoice|bill|phone|mobile|page|date|qty|quantity|item|description|particulars|"
    r"rate|price|hsn|taxable|amount|sr|s\.?\s*no|serial)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedLine:
    name: str
    quantity: Decimal
    purchase_price: Decimal | None


@dataclass(frozen=True)
class CatalogName:
    id: UUID
    name: str
    sku: str


def parse_document_text(text: str) -> list[ParsedLine]:
    rows: list[ParsedLine] = []
    for raw in text.splitlines():
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        rows.append(parsed)
        if len(rows) >= MAX_CAPTURE_ROWS:
            break
    if not rows:
        raise DomainError("no product lines could be read")
    return rows


def suggest_sku(name: str, taken: set[str]) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name.upper())
    base = "-".join(words)[:24].strip("-") or "ITEM"
    taken_folded = {item.casefold() for item in taken}
    if base.casefold() not in taken_folded:
        return base
    number = 2
    while f"{base}-{number}".casefold() in taken_folded:
        number += 1
    return f"{base}-{number}"


@dataclass(frozen=True)
class CaptureInstruction:
    action: str
    name: str
    sku: str
    product_id: UUID | None
    quantity: Decimal
    purchase_price: Decimal
    selling_price: Decimal


def instructions_from_rows(rows: list[dict[str, object]]) -> list[CaptureInstruction]:
    if not rows:
        raise DomainError("choose at least one row")
    if len(rows) > MAX_CAPTURE_ROWS:
        raise DomainError("a document can have at most 80 rows")
    instructions: list[CaptureInstruction] = []
    for index, row in enumerate(rows, start=1):
        try:
            instructions.append(_instruction(row))
        except DomainError as exc:
            raise DomainError(f"row {index}: {exc.message}") from exc
    if not any(item.action != "skip" for item in instructions):
        raise DomainError("choose at least one row")
    return instructions


def _instruction(row: dict[str, object]) -> CaptureInstruction:
    action = row.get("action")
    if action not in {"create", "add_stock", "skip"}:
        raise DomainError("action is invalid")
    name = str(row.get("name") or "").strip()
    sku = str(row.get("sku") or "").strip()
    product_id = _uuid(row.get("product_id"))
    quantity = _input_decimal(row.get("quantity"), "quantity")
    purchase_price = _input_decimal(row.get("purchase_price"), "purchase_price")
    selling_price = _input_decimal(row.get("selling_price"), "selling_price")
    if action == "skip":
        return CaptureInstruction(
            "skip",
            name,
            sku,
            product_id,
            quantity,
            purchase_price,
            selling_price,
        )
    if len(name) < 2:
        raise DomainError("name is required")
    if len(name) > 200:
        raise DomainError("name must be at most 200 characters")
    if action == "create":
        if not sku:
            raise DomainError("sku is required")
        if len(sku) > 64:
            raise DomainError("sku must be at most 64 characters")
    if action == "add_stock":
        if product_id is None:
            raise DomainError("product is required")
        if quantity <= 0:
            raise DomainError("quantity must be greater than 0")
    return CaptureInstruction(
        str(action),
        name,
        sku,
        product_id,
        quantity,
        purchase_price,
        selling_price,
    )


def _uuid(value: object) -> UUID | None:
    if value is None or value == "":
        return None
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise DomainError("product is invalid") from exc


def _input_decimal(value: object, field: str) -> Decimal:
    if value is None or value == "":
        return Decimal("0.0000")
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise DomainError(f"{field} is invalid") from exc
    if not parsed.is_finite() or parsed < 0:
        raise DomainError(f"{field} must be at least 0")
    quantized = parsed.quantize(_QUANTUM)
    if quantized >= Decimal("100000000000000"):
        raise DomainError(f"{field} is too large")
    return quantized


def match_catalog(name: str, catalog: list[CatalogName]) -> CatalogName | None:
    folded = _fold(name)
    if not folded:
        return None
    exact = [
        item
        for item in catalog
        if _fold(item.name) == folded or item.sku.casefold() == name.strip().casefold()
    ]
    if len(exact) == 1:
        return exact[0]
    return None


def _parse_line(raw: str) -> ParsedLine | None:
    cleaned = raw.replace("|", " ").replace("\t", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _LEADING_INDEX.sub("", cleaned)
    matches = list(_NUMBER.finditer(cleaned))
    if not matches:
        return None
    name = cleaned[: matches[0].start()].strip(" .-:")
    if len(name) < 2 or _SKIP_NAME.match(name):
        return None
    try:
        numbers = [_to_decimal(match.group()) for match in matches]
    except (InvalidOperation, DomainError):
        return None
    quantity, price = _figures(numbers)
    if quantity is None:
        return None
    return ParsedLine(name=name[:200], quantity=quantity, purchase_price=price)


def _figures(numbers: list[Decimal]) -> tuple[Decimal | None, Decimal | None]:
    usable = [number for number in numbers if number < Decimal("1000000")]
    if not usable:
        return None, None
    if len(usable) >= 3:
        quantity, rate, amount = usable[-3], usable[-2], usable[-1]
        tolerance = max(Decimal("1"), abs(amount) * Decimal("0.02"))
        if quantity > 0 and abs((quantity * rate) - amount) <= tolerance:
            return _money(quantity), _money(rate)
    if len(usable) >= 2:
        return _money(usable[-2]), _money(usable[-1])
    if usable[0] <= 0:
        return None, None
    return _money(usable[0]), None


def _to_decimal(token: str) -> Decimal:
    value = Decimal(token.replace(",", ""))
    if not value.is_finite() or value < 0:
        raise DomainError("amount is invalid")
    return value


def _money(value: Decimal) -> Decimal:
    return value.quantize(_QUANTUM)


def _fold(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))
