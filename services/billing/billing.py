from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.billing.inventory_client import InventoryClient, InventoryError
from services.billing.models import (
    BillLineModel,
    BillModel,
    CountryGstRateModel,
    CreditNoteModel,
    CustomerModel,
    GstRateModel,
    SellerProfileModel,
)

DEFAULT_COUNTRY_CODE = "IN"
from services.billing.tax import money, rupees, split_tax


class BillingError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _text(value: object, field: str, limit: int, required: bool = False) -> str:
    cleaned = str(value or "").strip()
    if required and not cleaned:
        raise BillingError(f"{field} is required")
    if len(cleaned) > limit:
        raise BillingError(f"{field} must be at most {limit} characters")
    return cleaned


def _country_code(value: object) -> str:
    cleaned = str(value or DEFAULT_COUNTRY_CODE).strip().upper()
    if len(cleaned) != 2 or not cleaned.isalpha():
        raise BillingError("country must be a 2-letter code")
    return cleaned


def _percent(value: object) -> Decimal:
    try:
        parsed = Decimal(str(value if value not in (None, "") else "0"))
    except InvalidOperation as exc:
        raise BillingError("gst rate is invalid") from exc
    if parsed < 0 or parsed > 100:
        raise BillingError("gst rate must be between 0 and 100")
    quantized = parsed.quantize(Decimal("0.01"))
    if quantized != parsed:
        raise BillingError("gst rate must have at most 2 decimal places")
    return quantized


def _quantity(value: object) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise BillingError("quantity is invalid") from exc
    if parsed <= 0:
        raise BillingError("quantity must be greater than 0")
    return money(parsed)


def _rate(value: object) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise BillingError("rate is invalid") from exc
    if parsed < 0:
        raise BillingError("rate must be at least 0")
    return money(parsed)


def same_state(seller_state: str, customer_state: str) -> bool:
    seller = seller_state.strip().casefold()
    customer = customer_state.strip().casefold()
    if not seller or not customer:
        return True
    return seller == customer


async def get_profile(session: AsyncSession, tenant_id: UUID) -> SellerProfileModel:
    profile = await session.get(SellerProfileModel, tenant_id)
    if profile is None:
        return SellerProfileModel(
            tenant_id=tenant_id,
            legal_name="",
            address="",
            state="",
            phone="",
            country_code=DEFAULT_COUNTRY_CODE,
            gstin="",
            invoice_prefix="INV",
            terms="",
            next_number=1,
        )
    return profile


async def save_profile(session: AsyncSession, tenant_id: UUID, body: dict) -> SellerProfileModel:
    profile = await session.get(SellerProfileModel, tenant_id)
    if profile is None:
        profile = SellerProfileModel(tenant_id=tenant_id, next_number=1)
        session.add(profile)
    profile.legal_name = _text(body.get("legal_name"), "legal name", 200)
    profile.address = _text(body.get("address"), "address", 2000)
    profile.state = _text(body.get("state"), "state", 80)
    profile.phone = _text(body.get("phone"), "phone", 20)
    profile.country_code = _country_code(body.get("country_code"))
    profile.gstin = _text(body.get("gstin"), "gstin", 15).upper()
    prefix = _text(body.get("invoice_prefix"), "invoice prefix", 16) or "INV"
    profile.invoice_prefix = prefix
    profile.terms = _text(body.get("terms"), "terms", 2000)
    await session.commit()
    return profile


async def list_country_rates(
    session: AsyncSession,
    country_code: str,
) -> list[CountryGstRateModel]:
    code = _country_code(country_code)
    return list(
        (
            await session.scalars(
                select(CountryGstRateModel)
                .where(CountryGstRateModel.country_code == code)
                .order_by(CountryGstRateModel.sort_order, CountryGstRateModel.percent)
            )
        ).all()
    )


async def ensure_tenant_gst_rates(session: AsyncSession, tenant_id: UUID) -> None:
    existing = await session.scalar(
        select(GstRateModel.id).where(GstRateModel.tenant_id == tenant_id).limit(1)
    )
    if existing is not None:
        return
    profile = await get_profile(session, tenant_id)
    catalog = await list_country_rates(session, profile.country_code)
    if not catalog:
        return
    for row in catalog:
        session.add(GstRateModel(id=uuid4(), tenant_id=tenant_id, percent=row.percent))
    await session.commit()


async def list_rates(session: AsyncSession, tenant_id: UUID) -> list[GstRateModel]:
    await ensure_tenant_gst_rates(session, tenant_id)
    return list(
        (
            await session.scalars(
                select(GstRateModel)
                .where(GstRateModel.tenant_id == tenant_id)
                .order_by(GstRateModel.percent)
            )
        ).all()
    )


async def add_rate(session: AsyncSession, tenant_id: UUID, body: dict) -> GstRateModel:
    percent = _percent(body.get("percent"))
    existing = await session.scalar(
        select(GstRateModel).where(
            GstRateModel.tenant_id == tenant_id,
            GstRateModel.percent == percent,
        )
    )
    if existing is not None:
        return existing
    rate = GstRateModel(id=uuid4(), tenant_id=tenant_id, percent=percent)
    session.add(rate)
    await session.commit()
    return rate


async def list_customers(
    session: AsyncSession,
    tenant_id: UUID,
    query: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[CustomerModel], int]:
    statement = select(CustomerModel).where(CustomerModel.tenant_id == tenant_id)
    cleaned = (query or "").strip()
    if cleaned:
        needle = _like(cleaned)
        filters = or_(
            CustomerModel.name.ilike(needle, escape="\\"),
            CustomerModel.phone.ilike(needle, escape="\\"),
            CustomerModel.address.ilike(needle, escape="\\"),
            CustomerModel.state.ilike(needle, escape="\\"),
            CustomerModel.gstin.ilike(needle, escape="\\"),
        )
        statement = statement.where(filters)
        total = int(
            await session.scalar(
                select(func.count())
                .select_from(CustomerModel)
                .where(CustomerModel.tenant_id == tenant_id)
                .where(filters)
            )
            or 0
        )
        rows = list(
            (
                await session.scalars(
                    statement.order_by(CustomerModel.name).offset(offset).limit(limit)
                )
            ).all()
        )
        return rows, total
    rows = list((await session.scalars(statement.order_by(CustomerModel.name))).all())
    return rows, len(rows)


def _parse_day(value: str | None, field: str):
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    try:
        day = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise BillingError(f"{field} must be a date") from exc
    start = datetime.combine(day, time.min, ZoneInfo("Asia/Kolkata"))
    if field == "to":
        return start + timedelta(days=1)
    return start


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _customer_fields(body: dict) -> dict[str, str]:
    return {
        "name": _text(body.get("name"), "name", 200, required=True),
        "phone": _text(body.get("phone"), "phone", 20),
        "address": _text(body.get("address"), "address", 2000),
        "state": _text(body.get("state"), "state", 80),
        "gstin": _text(body.get("gstin"), "gstin", 15).upper(),
    }


async def get_customer(
    session: AsyncSession,
    tenant_id: UUID,
    customer_id: UUID,
) -> CustomerModel:
    customer = await session.get(CustomerModel, customer_id)
    if customer is None or customer.tenant_id != tenant_id:
        raise BillingError("customer was not found")
    return customer


async def add_customer(session: AsyncSession, tenant_id: UUID, body: dict) -> CustomerModel:
    fields = _customer_fields(body)
    customer = CustomerModel(
        id=uuid4(),
        tenant_id=tenant_id,
        name=fields["name"],
        phone=fields["phone"],
        address=fields["address"],
        state=fields["state"],
        gstin=fields["gstin"],
    )
    session.add(customer)
    await session.commit()
    return customer


async def update_customer(
    session: AsyncSession,
    tenant_id: UUID,
    customer_id: UUID,
    body: dict,
) -> CustomerModel:
    customer = await get_customer(session, tenant_id, customer_id)
    fields = _customer_fields(body)
    customer.name = fields["name"]
    customer.phone = fields["phone"]
    customer.address = fields["address"]
    customer.state = fields["state"]
    customer.gstin = fields["gstin"]
    await session.commit()
    return customer


async def list_bills(
    session: AsyncSession,
    tenant_id: UUID,
    query: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[BillModel]:
    statement = select(BillModel).where(BillModel.tenant_id == tenant_id)
    cleaned = (query or "").strip()
    if cleaned:
        needle = _like(cleaned)
        statement = statement.where(
            or_(
                BillModel.number.ilike(needle, escape="\\"),
                BillModel.customer_name.ilike(needle, escape="\\"),
            )
        )
    if status:
        if status not in {"draft", "confirmed", "cancelled"}:
            raise BillingError("status is invalid")
        statement = statement.where(BillModel.status == status)
    start = _parse_day(date_from, "from")
    end = _parse_day(date_to, "to")
    if start is not None:
        statement = statement.where(BillModel.created_at >= start)
    if end is not None:
        statement = statement.where(BillModel.created_at < end)
    statement = statement.order_by(BillModel.created_at.desc())
    return list((await session.scalars(statement)).all())


async def get_bill(session: AsyncSession, tenant_id: UUID, bill_id: UUID) -> BillModel:
    bill = await session.get(BillModel, bill_id)
    if bill is None or bill.tenant_id != tenant_id:
        raise BillingError("bill was not found")
    return bill


async def bill_lines(session: AsyncSession, bill_id: UUID) -> list[BillLineModel]:
    return list(
        (
            await session.scalars(
                select(BillLineModel)
                .where(BillLineModel.bill_id == bill_id)
                .order_by(BillLineModel.sort_order)
            )
        ).all()
    )


async def create_bill(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    body: dict,
) -> BillModel:
    bill = BillModel(id=uuid4(), tenant_id=tenant_id, status="draft", customer_id=None)
    session.add(bill)
    await session.flush()
    await _apply_draft(session, inventory, tenant_id, bill, body)
    await session.commit()
    return bill


async def update_bill(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    bill_id: UUID,
    body: dict,
) -> BillModel:
    bill = await get_bill(session, tenant_id, bill_id)
    if bill.status != "draft":
        raise BillingError("only a draft bill can be changed")
    await _apply_draft(session, inventory, tenant_id, bill, body)
    bill.updated_at = datetime.now(UTC)
    await session.commit()
    return bill


async def approve_bill(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    bill_id: UUID,
) -> BillModel:
    bill = await get_bill(session, tenant_id, bill_id)
    if bill.status == "confirmed":
        return bill
    if bill.status != "draft":
        raise BillingError("only a draft bill can be approved")
    profile = await get_profile(session, tenant_id)
    if not profile.legal_name.strip() or not profile.state.strip():
        raise BillingError("save the seller name and state before approving a bill")
    if bill.customer_id is None:
        raise BillingError("choose a customer")
    customer = await session.get(CustomerModel, bill.customer_id)
    if customer is None or customer.tenant_id != tenant_id:
        raise BillingError("customer was not found")
    lines = await bill_lines(session, bill.id)
    if not lines:
        raise BillingError("add at least one product")
    _price_lines(lines, profile.state, customer.state)
    _store_totals(bill, lines)
    try:
        await inventory.record_sale(
            tenant_id,
            bill.id,
            [(line.product_id, line.quantity) for line in lines],
        )
    except InventoryError as exc:
        raise BillingError(exc.message) from exc
    bill.seller_name = profile.legal_name
    bill.seller_address = profile.address
    bill.seller_state = profile.state
    bill.seller_phone = profile.phone
    bill.seller_gstin = profile.gstin
    bill.seller_terms = profile.terms
    bill.customer_name = customer.name
    bill.customer_phone = customer.phone
    bill.customer_address = customer.address
    bill.customer_state = customer.state
    bill.customer_gstin = customer.gstin
    year = datetime.now(UTC).year
    bill.number = f"{profile.invoice_prefix}-{year}-{profile.next_number:04d}"
    profile.next_number += 1
    bill.status = "confirmed"
    bill.confirmed_at = datetime.now(UTC)
    bill.updated_at = bill.confirmed_at
    await session.commit()
    return bill


async def cancel_bill(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    bill_id: UUID,
) -> BillModel:
    bill = await get_bill(session, tenant_id, bill_id)
    if bill.status == "cancelled":
        return bill
    if bill.status != "confirmed":
        raise BillingError("only a confirmed bill can be cancelled")
    credited = await session.scalar(
        select(CreditNoteModel.id).where(
            CreditNoteModel.bill_id == bill.id,
            CreditNoteModel.status == "confirmed",
        )
    )
    if credited is not None:
        raise BillingError("cancel the credit notes before cancelling this bill")
    try:
        await inventory.restore_sale(tenant_id, bill.id)
    except InventoryError as exc:
        raise BillingError(exc.message) from exc
    bill.status = "cancelled"
    bill.updated_at = datetime.now(UTC)
    await session.commit()
    return bill


async def preview_bill(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    body: dict,
) -> dict:
    raw_lines = body.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        return _empty_preview()
    built, profile, customer = await _build_draft_lines(
        session,
        inventory,
        tenant_id,
        body,
        uuid4(),
    )
    customer_state = customer.state if customer else ""
    return _preview_payload(built, profile.state, customer_state)


async def _resolve_customer(
    session: AsyncSession,
    tenant_id: UUID,
    body: dict,
) -> CustomerModel | None:
    customer_id = body.get("customer_id") or None
    if not customer_id:
        return None
    try:
        parsed = UUID(str(customer_id))
    except ValueError as exc:
        raise BillingError("customer is invalid") from exc
    customer = await session.get(CustomerModel, parsed)
    if customer is None or customer.tenant_id != tenant_id:
        raise BillingError("customer was not found")
    return customer


async def _build_draft_lines(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    body: dict,
    bill_id: UUID,
) -> tuple[list[BillLineModel], SellerProfileModel, CustomerModel | None]:
    customer = await _resolve_customer(session, tenant_id, body)
    profile = await get_profile(session, tenant_id)
    raw_lines = body.get("lines")
    if not isinstance(raw_lines, list):
        raise BillingError("lines are required")
    if len(raw_lines) > 80:
        raise BillingError("a bill can have at most 80 lines")
    built: list[BillLineModel] = []
    for index, raw in enumerate(raw_lines):
        if not isinstance(raw, dict):
            raise BillingError(f"row {index + 1}: line is invalid")
        try:
            product_id = UUID(str(raw.get("product_id") or ""))
        except ValueError as exc:
            raise BillingError(f"row {index + 1}: product is invalid") from exc
        try:
            product = await inventory.get_product(tenant_id, product_id)
        except InventoryError as exc:
            raise BillingError(f"row {index + 1}: {exc.message}") from exc
        quantity = _quantity(raw.get("quantity"))
        supplied_rate = raw.get("rate")
        rate = _rate(product.selling_price if supplied_rate in (None, "") else supplied_rate)
        percent_source = raw.get("gst_percent")
        if percent_source in (None, ""):
            percent_source = product.gst_rate if product.gst_rate is not None else 0
        percent = _percent(percent_source)
        built.append(
            BillLineModel(
                id=uuid4(),
                bill_id=bill_id,
                product_id=product_id,
                name=product.name,
                sku=product.sku,
                hsn_code=product.hsn_code,
                quantity=quantity,
                rate=rate,
                gst_percent=percent,
                taxable=Decimal("0"),
                cgst=Decimal("0"),
                sgst=Decimal("0"),
                igst=Decimal("0"),
                line_total=Decimal("0"),
                sort_order=index,
            )
        )
    _price_lines(built, profile.state, customer.state if customer else "")
    return built, profile, customer


async def _apply_draft(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    bill: BillModel,
    body: dict,
) -> None:
    customer = await _resolve_customer(session, tenant_id, body)
    if customer:
        bill.customer_id = customer.id
        bill.customer_name = customer.name
        bill.customer_state = customer.state
    else:
        bill.customer_id = None
    await session.execute(delete(BillLineModel).where(BillLineModel.bill_id == bill.id))
    built, _, _ = await _build_draft_lines(session, inventory, tenant_id, body, bill.id)
    for line in built:
        session.add(line)
    _store_totals(bill, built)
    bill.updated_at = datetime.now(UTC)


def _price_lines(lines: list[BillLineModel], seller_state: str, customer_state: str) -> None:
    together = same_state(seller_state, customer_state)
    for line in lines:
        taxable = money(line.quantity * line.rate)
        cgst, sgst, igst = split_tax(taxable, line.gst_percent, together)
        line.taxable = taxable
        line.cgst = cgst
        line.sgst = sgst
        line.igst = igst
        line.line_total = money(taxable + cgst + sgst + igst)


def _store_totals(bill: BillModel, lines: list[BillLineModel]) -> None:
    totals = _totals_from_lines(lines)
    bill.subtotal = totals["subtotal"]
    bill.tax_total = totals["tax_total"]
    bill.round_off = totals["round_off"]
    bill.grand_total = totals["grand_total"]


def _totals_from_lines(lines: list[BillLineModel]) -> dict[str, Decimal]:
    subtotal = money(sum((line.taxable for line in lines), Decimal("0")))
    tax_total = money(sum((line.cgst + line.sgst + line.igst for line in lines), Decimal("0")))
    exact = subtotal + tax_total
    grand = rupees(exact)
    return {
        "subtotal": subtotal,
        "tax_total": tax_total,
        "round_off": money(grand - exact),
        "grand_total": money(grand),
    }


def _money_text(value: Decimal) -> str:
    return format(value, "f")


def _empty_preview() -> dict:
    return {
        "interstate": False,
        "subtotal": "0",
        "cgst_total": "0",
        "sgst_total": "0",
        "igst_total": "0",
        "tax_total": "0",
        "round_off": "0",
        "grand_total": "0",
        "tax_summary": [],
        "lines": [],
    }


def _preview_line(line: BillLineModel) -> dict:
    return {
        "product_id": str(line.product_id),
        "name": line.name,
        "sku": line.sku,
        "hsn_code": line.hsn_code,
        "quantity": _money_text(line.quantity),
        "rate": _money_text(line.rate),
        "gst_percent": _money_text(line.gst_percent),
        "taxable": _money_text(line.taxable),
        "cgst": _money_text(line.cgst),
        "sgst": _money_text(line.sgst),
        "igst": _money_text(line.igst),
        "line_total": _money_text(line.line_total),
    }


def _tax_summary_payload(lines: list[BillLineModel]) -> list[dict]:
    grouped: dict[Decimal, list[Decimal]] = defaultdict(
        lambda: [Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")]
    )
    for line in lines:
        percent = line.gst_percent.quantize(Decimal("0.01"))
        bucket = grouped[percent]
        bucket[0] += line.taxable
        bucket[1] += line.cgst
        bucket[2] += line.sgst
        bucket[3] += line.igst
    rows: list[dict] = []
    for percent in sorted(grouped):
        taxable, cgst, sgst, igst = grouped[percent]
        rows.append(
            {
                "gst_percent": _money_text(percent),
                "taxable": _money_text(money(taxable)),
                "cgst": _money_text(money(cgst)),
                "sgst": _money_text(money(sgst)),
                "igst": _money_text(money(igst)),
            }
        )
    return rows


def _preview_payload(
    lines: list[BillLineModel],
    seller_state: str,
    customer_state: str,
) -> dict:
    together = same_state(seller_state, customer_state)
    totals = _totals_from_lines(lines)
    cgst_total = money(sum((line.cgst for line in lines), Decimal("0")))
    sgst_total = money(sum((line.sgst for line in lines), Decimal("0")))
    igst_total = money(sum((line.igst for line in lines), Decimal("0")))
    return {
        "interstate": not together,
        "subtotal": _money_text(totals["subtotal"]),
        "cgst_total": _money_text(cgst_total),
        "sgst_total": _money_text(sgst_total),
        "igst_total": _money_text(igst_total),
        "tax_total": _money_text(totals["tax_total"]),
        "round_off": _money_text(totals["round_off"]),
        "grand_total": _money_text(totals["grand_total"]),
        "tax_summary": _tax_summary_payload(lines),
        "lines": [_preview_line(line) for line in lines],
    }
