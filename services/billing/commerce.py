from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.billing.billing import (
    BillingError,
    _like,
    _parse_day,
    _quantity,
    _rate,
    _text,
    bill_lines,
    get_bill,
    same_state,
)
from services.billing.inventory_client import InventoryClient, InventoryError
from services.billing.models import (
    BillModel,
    CreditNoteLineModel,
    CreditNoteModel,
    PaymentModel,
    PurchaseLineModel,
    PurchaseModel,
    SellerProfileModel,
    SupplierModel,
)
from services.billing.tax import money, rupees, split_tax

IST = ZoneInfo("Asia/Kolkata")
METHODS = {"cash", "upi", "bank", "pos"}
REFERENCE_LABELS = {
    "upi": "UPI transaction id",
    "pos": "POS reference",
    "bank": "bank reference",
}


async def outstanding_for(
    session: AsyncSession,
    tenant_id: UUID,
    customer_ids: list[UUID],
) -> dict[UUID, Decimal]:
    if not customer_ids:
        return {}
    billed = dict(
        (
            await session.execute(
                select(BillModel.customer_id, func.coalesce(func.sum(BillModel.grand_total), 0))
                .where(
                    BillModel.tenant_id == tenant_id,
                    BillModel.status == "confirmed",
                    BillModel.customer_id.in_(customer_ids),
                )
                .group_by(BillModel.customer_id)
            )
        ).all()
    )
    paid = dict(
        (
            await session.execute(
                select(BillModel.customer_id, func.coalesce(func.sum(PaymentModel.amount), 0))
                .join(PaymentModel, PaymentModel.bill_id == BillModel.id)
                .where(
                    BillModel.tenant_id == tenant_id,
                    BillModel.status == "confirmed",
                    BillModel.customer_id.in_(customer_ids),
                )
                .group_by(BillModel.customer_id)
            )
        ).all()
    )
    credited = dict(
        (
            await session.execute(
                select(
                    BillModel.customer_id,
                    func.coalesce(func.sum(CreditNoteModel.grand_total), 0),
                )
                .join(CreditNoteModel, CreditNoteModel.bill_id == BillModel.id)
                .where(
                    BillModel.tenant_id == tenant_id,
                    BillModel.status == "confirmed",
                    CreditNoteModel.status == "confirmed",
                    BillModel.customer_id.in_(customer_ids),
                )
                .group_by(BillModel.customer_id)
            )
        ).all()
    )
    return {
        customer_id: money(
            Decimal(billed.get(customer_id, 0))
            - Decimal(paid.get(customer_id, 0))
            - Decimal(credited.get(customer_id, 0))
        )
        for customer_id in customer_ids
    }


async def payments_for(session: AsyncSession, bill_id: UUID) -> list[PaymentModel]:
    return list(
        (
            await session.scalars(
                select(PaymentModel)
                .where(PaymentModel.bill_id == bill_id)
                .order_by(PaymentModel.created_at)
            )
        ).all()
    )


async def credit_notes_for(session: AsyncSession, bill_id: UUID) -> list[CreditNoteModel]:
    return list(
        (
            await session.scalars(
                select(CreditNoteModel)
                .where(CreditNoteModel.bill_id == bill_id, CreditNoteModel.status == "confirmed")
                .order_by(CreditNoteModel.created_at)
            )
        ).all()
    )


async def returned_by_line(session: AsyncSession, bill_id: UUID) -> dict[UUID, Decimal]:
    rows = (
        await session.execute(
            select(
                CreditNoteLineModel.bill_line_id,
                func.coalesce(func.sum(CreditNoteLineModel.quantity), 0),
            )
            .join(CreditNoteModel, CreditNoteModel.id == CreditNoteLineModel.credit_note_id)
            .where(CreditNoteModel.bill_id == bill_id, CreditNoteModel.status == "confirmed")
            .group_by(CreditNoteLineModel.bill_line_id)
        )
    ).all()
    return {row[0]: Decimal(row[1]) for row in rows}


def balance_of(grand: Decimal, paid: Decimal, credited: Decimal, status: str) -> Decimal:
    if status != "confirmed":
        return Decimal("0.0000")
    return money(grand - paid - credited)


async def add_payment(
    session: AsyncSession,
    tenant_id: UUID,
    bill_id: UUID,
    body: dict,
) -> PaymentModel:
    bill = await get_bill(session, tenant_id, bill_id)
    if bill.status != "confirmed":
        raise BillingError("record a payment on a confirmed bill")
    method = _text(body.get("method"), "method", 16, required=True).casefold()
    if method not in METHODS:
        raise BillingError("method must be cash, upi, bank, or pos")
    amount = _quantity(body.get("amount"))
    reference = _text(body.get("reference"), "reference", 64)
    if method == "cash":
        reference = ""
    elif not reference:
        raise BillingError(f"enter the {REFERENCE_LABELS[method]}")
    note = _text(body.get("note"), "note", 200)
    paid = sum((row.amount for row in await payments_for(session, bill.id)), Decimal("0"))
    credited = sum(
        (row.grand_total for row in await credit_notes_for(session, bill.id)),
        Decimal("0"),
    )
    due = balance_of(bill.grand_total, paid, credited, bill.status)
    if amount > due:
        raise BillingError("payment is more than the balance")
    payment = PaymentModel(
        id=uuid4(),
        tenant_id=tenant_id,
        bill_id=bill.id,
        method=method,
        amount=amount,
        reference=reference,
        note=note,
    )
    session.add(payment)
    await session.commit()
    return payment


async def list_suppliers(
    session: AsyncSession,
    tenant_id: UUID,
    query: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[SupplierModel], int]:
    statement = select(SupplierModel).where(SupplierModel.tenant_id == tenant_id)
    cleaned = (query or "").strip()
    if cleaned:
        needle = _like(cleaned)
        filters = (
            SupplierModel.name.ilike(needle, escape="\\")
            | SupplierModel.phone.ilike(needle, escape="\\")
            | SupplierModel.gstin.ilike(needle, escape="\\")
        )
        statement = statement.where(filters)
        total = int(
            await session.scalar(
                select(func.count())
                .select_from(SupplierModel)
                .where(SupplierModel.tenant_id == tenant_id)
                .where(filters)
            )
            or 0
        )
        rows = list(
            (
                await session.scalars(
                    statement.order_by(SupplierModel.name).offset(offset).limit(limit)
                )
            ).all()
        )
        return rows, total
    rows = list((await session.scalars(statement.order_by(SupplierModel.name))).all())
    return rows, len(rows)


def _supplier_fields(body: dict) -> dict[str, str]:
    return {
        "name": _text(body.get("name"), "name", 200, required=True),
        "phone": _text(body.get("phone"), "phone", 20),
        "address": _text(body.get("address"), "address", 2000),
        "state": _text(body.get("state"), "state", 80),
        "gstin": _text(body.get("gstin"), "gstin", 15).upper(),
    }


async def get_supplier(
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
) -> SupplierModel:
    supplier = await session.get(SupplierModel, supplier_id)
    if supplier is None or supplier.tenant_id != tenant_id:
        raise BillingError("supplier was not found")
    return supplier


async def add_supplier(session: AsyncSession, tenant_id: UUID, body: dict) -> SupplierModel:
    fields = _supplier_fields(body)
    supplier = SupplierModel(
        id=uuid4(),
        tenant_id=tenant_id,
        name=fields["name"],
        phone=fields["phone"],
        address=fields["address"],
        state=fields["state"],
        gstin=fields["gstin"],
    )
    session.add(supplier)
    await session.commit()
    return supplier


async def update_supplier(
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
    body: dict,
) -> SupplierModel:
    supplier = await get_supplier(session, tenant_id, supplier_id)
    fields = _supplier_fields(body)
    supplier.name = fields["name"]
    supplier.phone = fields["phone"]
    supplier.address = fields["address"]
    supplier.state = fields["state"]
    supplier.gstin = fields["gstin"]
    await session.commit()
    return supplier


async def list_purchases(session: AsyncSession, tenant_id: UUID) -> list[PurchaseModel]:
    return list(
        (
            await session.scalars(
                select(PurchaseModel)
                .where(PurchaseModel.tenant_id == tenant_id)
                .order_by(PurchaseModel.created_at.desc())
            )
        ).all()
    )


async def get_purchase(session: AsyncSession, tenant_id: UUID, purchase_id: UUID) -> PurchaseModel:
    purchase = await session.get(PurchaseModel, purchase_id)
    if purchase is None or purchase.tenant_id != tenant_id:
        raise BillingError("purchase was not found")
    return purchase


async def purchase_lines(session: AsyncSession, purchase_id: UUID) -> list[PurchaseLineModel]:
    return list(
        (
            await session.scalars(
                select(PurchaseLineModel)
                .where(PurchaseLineModel.purchase_id == purchase_id)
                .order_by(PurchaseLineModel.sort_order)
            )
        ).all()
    )


async def create_purchase(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    body: dict,
) -> PurchaseModel:
    purchase = PurchaseModel(id=uuid4(), tenant_id=tenant_id, status="draft", supplier_id=None)
    session.add(purchase)
    await session.flush()
    await _apply_purchase(session, inventory, tenant_id, purchase, body)
    await session.commit()
    return purchase


async def update_purchase(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    purchase_id: UUID,
    body: dict,
) -> PurchaseModel:
    purchase = await get_purchase(session, tenant_id, purchase_id)
    if purchase.status != "draft":
        raise BillingError("only a draft purchase can be changed")
    await _apply_purchase(session, inventory, tenant_id, purchase, body)
    purchase.updated_at = datetime.now(UTC)
    await session.commit()
    return purchase


async def confirm_purchase(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    purchase_id: UUID,
) -> PurchaseModel:
    purchase = await get_purchase(session, tenant_id, purchase_id)
    if purchase.status == "confirmed":
        return purchase
    if purchase.status != "draft":
        raise BillingError("only a draft purchase can be confirmed")
    if purchase.supplier_id is None:
        raise BillingError("choose a supplier")
    supplier = await session.get(SupplierModel, purchase.supplier_id)
    if supplier is None or supplier.tenant_id != tenant_id:
        raise BillingError("supplier was not found")
    lines = await purchase_lines(session, purchase.id)
    if not lines:
        raise BillingError("add at least one product")
    try:
        await inventory.record_purchase(
            tenant_id,
            purchase.id,
            [(line.product_id, line.quantity, line.rate) for line in lines],
        )
    except InventoryError as exc:
        raise BillingError(exc.message) from exc
    profile = await _number_source(session, tenant_id)
    year = datetime.now(UTC).year
    purchase.number = f"PUR-{year}-{profile.next_purchase_number:04d}"
    profile.next_purchase_number += 1
    purchase.supplier_name = supplier.name
    purchase.supplier_phone = supplier.phone
    purchase.supplier_address = supplier.address
    purchase.supplier_state = supplier.state
    purchase.supplier_gstin = supplier.gstin
    purchase.status = "confirmed"
    purchase.updated_at = datetime.now(UTC)
    await session.commit()
    return purchase


async def cancel_purchase(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    purchase_id: UUID,
) -> PurchaseModel:
    purchase = await get_purchase(session, tenant_id, purchase_id)
    if purchase.status == "cancelled":
        return purchase
    if purchase.status != "confirmed":
        raise BillingError("only a confirmed purchase can be cancelled")
    try:
        await inventory.restore_purchase(tenant_id, purchase.id)
    except InventoryError as exc:
        raise BillingError(exc.message) from exc
    purchase.status = "cancelled"
    purchase.updated_at = datetime.now(UTC)
    await session.commit()
    return purchase


async def issue_credit_note(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    bill_id: UUID,
    body: dict,
) -> CreditNoteModel:
    bill = await get_bill(session, tenant_id, bill_id)
    if bill.status != "confirmed":
        raise BillingError("a credit note needs a confirmed bill")
    lines = await bill_lines(session, bill.id)
    by_id = {line.id: line for line in lines}
    already = await returned_by_line(session, bill.id)
    raw_lines = body.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise BillingError("choose at least one quantity")
    note = CreditNoteModel(
        id=uuid4(),
        tenant_id=tenant_id,
        bill_id=bill.id,
        status="draft",
        subtotal=Decimal("0"),
        tax_total=Decimal("0"),
        round_off=Decimal("0"),
        grand_total=Decimal("0"),
    )
    built: list[CreditNoteLineModel] = []
    together = same_state(bill.seller_state, bill.customer_state)
    for index, raw in enumerate(raw_lines):
        if not isinstance(raw, dict):
            raise BillingError(f"row {index + 1}: line is invalid")
        try:
            line_id = UUID(str(raw.get("bill_line_id") or ""))
        except ValueError as exc:
            raise BillingError(f"row {index + 1}: line is invalid") from exc
        source = by_id.get(line_id)
        if source is None:
            raise BillingError(f"row {index + 1}: line is not on this bill")
        quantity = _quantity(raw.get("quantity"))
        remaining = source.quantity - already.get(source.id, Decimal("0"))
        if quantity > remaining:
            raise BillingError(f"{source.name} can return at most {remaining}")
        taxable = money(quantity * source.rate)
        cgst, sgst, igst = split_tax(taxable, source.gst_percent, together)
        built.append(
            CreditNoteLineModel(
                id=uuid4(),
                credit_note_id=note.id,
                bill_line_id=source.id,
                product_id=source.product_id,
                name=source.name,
                sku=source.sku,
                hsn_code=source.hsn_code,
                quantity=quantity,
                rate=source.rate,
                gst_percent=source.gst_percent,
                taxable=taxable,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                line_total=money(taxable + cgst + sgst + igst),
                sort_order=index,
            )
        )
    subtotal = money(sum((line.taxable for line in built), Decimal("0")))
    tax_total = money(sum((line.cgst + line.sgst + line.igst for line in built), Decimal("0")))
    exact = subtotal + tax_total
    grand = rupees(exact)
    note.subtotal = subtotal
    note.tax_total = tax_total
    note.round_off = money(grand - exact)
    note.grand_total = money(grand)
    session.add(note)
    await session.flush()
    for line in built:
        session.add(line)
    await session.flush()
    try:
        await inventory.record_return(
            tenant_id,
            note.id,
            [(line.product_id, line.quantity) for line in built],
        )
    except InventoryError as exc:
        raise BillingError(exc.message) from exc
    profile = await _number_source(session, tenant_id)
    year = datetime.now(UTC).year
    note.number = f"CN-{year}-{profile.next_credit_number:04d}"
    profile.next_credit_number += 1
    note.status = "confirmed"
    await session.commit()
    return note


async def credit_lines(session: AsyncSession, note_id: UUID) -> list[CreditNoteLineModel]:
    return list(
        (
            await session.scalars(
                select(CreditNoteLineModel)
                .where(CreditNoteLineModel.credit_note_id == note_id)
                .order_by(CreditNoteLineModel.sort_order)
            )
        ).all()
    )


async def day_book(session: AsyncSession, tenant_id: UUID, day: str | None) -> dict:
    start = _parse_day(day, "date")
    if start is None:
        today = datetime.now(IST).date()
        start = _parse_day(today.isoformat(), "date")
    end = _parse_day(start.astimezone(IST).date().isoformat(), "to") if start else None
    bills = list(
        (
            await session.scalars(
                select(BillModel)
                .where(
                    BillModel.tenant_id == tenant_id,
                    BillModel.status == "confirmed",
                    BillModel.confirmed_at >= start,
                    BillModel.confirmed_at < end,
                )
                .order_by(BillModel.confirmed_at)
            )
        ).all()
    )
    notes = list(
        (
            await session.scalars(
                select(CreditNoteModel)
                .where(
                    CreditNoteModel.tenant_id == tenant_id,
                    CreditNoteModel.status == "confirmed",
                    CreditNoteModel.created_at >= start,
                    CreditNoteModel.created_at < end,
                )
                .order_by(CreditNoteModel.created_at)
            )
        ).all()
    )
    return {"start": start, "bills": bills, "notes": notes}


async def gst_summary(session: AsyncSession, tenant_id: UUID, month: str | None) -> dict:
    cleaned = (month or "").strip() or datetime.now(IST).strftime("%Y-%m")
    try:
        year_text, month_text = cleaned.split("-")
        year = int(year_text)
        month_number = int(month_text)
        start_day = datetime(year, month_number, 1, tzinfo=IST)
    except (ValueError, TypeError) as exc:
        raise BillingError("month must look like 2026-11") from exc
    if month_number == 12:
        end_day = datetime(year + 1, 1, 1, tzinfo=IST)
    else:
        end_day = datetime(year, month_number + 1, 1, tzinfo=IST)
    bills = list(
        (
            await session.scalars(
                select(BillModel).where(
                    BillModel.tenant_id == tenant_id,
                    BillModel.status == "confirmed",
                    BillModel.confirmed_at >= start_day,
                    BillModel.confirmed_at < end_day,
                )
            )
        ).all()
    )
    notes = list(
        (
            await session.scalars(
                select(CreditNoteModel).where(
                    CreditNoteModel.tenant_id == tenant_id,
                    CreditNoteModel.status == "confirmed",
                    CreditNoteModel.created_at >= start_day,
                    CreditNoteModel.created_at < end_day,
                )
            )
        ).all()
    )
    bill_ids = [bill.id for bill in bills]
    note_ids = [note.id for note in notes]
    bill_tax = await _tax_parts(session, bill_ids, credit=False)
    note_tax = await _tax_parts(session, note_ids, credit=True)
    return {
        "month": f"{year:04d}-{month_number:02d}",
        "taxable": money(bill_tax[0] - note_tax[0]),
        "cgst": money(bill_tax[1] - note_tax[1]),
        "sgst": money(bill_tax[2] - note_tax[2]),
        "igst": money(bill_tax[3] - note_tax[3]),
        "grand_total": money(
            sum((bill.grand_total for bill in bills), Decimal("0"))
            - sum((note.grand_total for note in notes), Decimal("0"))
        ),
    }


async def _tax_parts(
    session: AsyncSession,
    ids: list[UUID],
    credit: bool,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    if not ids:
        zero = Decimal("0")
        return zero, zero, zero, zero
    if credit:
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(CreditNoteLineModel.taxable), 0),
                    func.coalesce(func.sum(CreditNoteLineModel.cgst), 0),
                    func.coalesce(func.sum(CreditNoteLineModel.sgst), 0),
                    func.coalesce(func.sum(CreditNoteLineModel.igst), 0),
                ).where(CreditNoteLineModel.credit_note_id.in_(ids))
            )
        ).one()
    else:
        from services.billing.models import BillLineModel

        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(BillLineModel.taxable), 0),
                    func.coalesce(func.sum(BillLineModel.cgst), 0),
                    func.coalesce(func.sum(BillLineModel.sgst), 0),
                    func.coalesce(func.sum(BillLineModel.igst), 0),
                ).where(BillLineModel.bill_id.in_(ids))
            )
        ).one()
    return Decimal(row[0]), Decimal(row[1]), Decimal(row[2]), Decimal(row[3])


async def _number_source(session: AsyncSession, tenant_id: UUID) -> SellerProfileModel:
    profile = await session.get(SellerProfileModel, tenant_id)
    if profile is None:
        profile = SellerProfileModel(
            tenant_id=tenant_id,
            legal_name="",
            address="",
            state="",
            phone="",
            gstin="",
            invoice_prefix="INV",
            terms="",
            next_number=1,
            next_purchase_number=1,
            next_credit_number=1,
        )
        session.add(profile)
        await session.flush()
    return profile


async def _apply_purchase(
    session: AsyncSession,
    inventory: InventoryClient,
    tenant_id: UUID,
    purchase: PurchaseModel,
    body: dict,
) -> None:
    from sqlalchemy import delete

    supplier_id = body.get("supplier_id") or None
    if supplier_id:
        try:
            parsed = UUID(str(supplier_id))
        except ValueError as exc:
            raise BillingError("supplier is invalid") from exc
        supplier = await session.get(SupplierModel, parsed)
        if supplier is None or supplier.tenant_id != tenant_id:
            raise BillingError("supplier was not found")
        purchase.supplier_id = supplier.id
        purchase.supplier_name = supplier.name
    else:
        purchase.supplier_id = None
    raw_lines = body.get("lines")
    if not isinstance(raw_lines, list):
        raise BillingError("lines are required")
    if len(raw_lines) > 80:
        raise BillingError("a purchase can have at most 80 lines")
    await session.execute(
        delete(PurchaseLineModel).where(PurchaseLineModel.purchase_id == purchase.id)
    )
    total = Decimal("0")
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
        supplied = raw.get("rate")
        rate = _rate(Decimal("0") if supplied in (None, "") else supplied)
        line_total = money(quantity * rate)
        total += line_total
        session.add(
            PurchaseLineModel(
                id=uuid4(),
                purchase_id=purchase.id,
                product_id=product_id,
                name=product.name,
                sku=product.sku,
                quantity=quantity,
                rate=rate,
                line_total=line_total,
                sort_order=index,
            )
        )
    purchase.subtotal = money(total)
    purchase.updated_at = datetime.now(UTC)
