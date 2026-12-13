from __future__ import annotations

from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from services.billing.billing import (
    BillingError,
    add_customer,
    add_rate,
    get_customer,
    approve_bill,
    bill_lines,
    cancel_bill,
    create_bill,
    get_bill,
    get_profile,
    list_bills,
    list_customers,
    list_rates,
    preview_bill,
    save_profile,
    update_bill,
    update_customer,
)
from services.billing.commerce import (
    add_payment,
    add_supplier,
    get_supplier,
    update_supplier,
    balance_of,
    cancel_purchase,
    confirm_purchase,
    create_purchase,
    credit_lines,
    credit_notes_for,
    day_book,
    get_purchase,
    gst_summary,
    issue_credit_note,
    list_purchases,
    list_suppliers,
    outstanding_for,
    payments_for,
    purchase_lines,
    returned_by_line,
    update_purchase,
)
from services.billing.inventory_client import InventoryClient
from services.billing.invoice_pdf import render_invoice
from services.billing.models import (
    BillLineModel,
    BillModel,
    CreditNoteModel,
    CustomerModel,
    GstRateModel,
    PurchaseLineModel,
    PurchaseModel,
    SellerProfileModel,
    SupplierModel,
)
from services.bootstrap.dependencies import get_tenant_id

router = APIRouter(prefix="/api/v1/billing")


class Payload(BaseModel):
    model_config = {"extra": "allow"}


def _money(value: Decimal) -> str:
    return format(value, "f")


def _profile(profile: SellerProfileModel) -> dict:
    return {
        "legal_name": profile.legal_name,
        "address": profile.address,
        "state": profile.state,
        "phone": profile.phone,
        "country_code": profile.country_code,
        "gstin": profile.gstin,
        "invoice_prefix": profile.invoice_prefix,
        "terms": profile.terms,
    }


def _line(line: BillLineModel) -> dict:
    return {
        "id": str(line.id),
        "product_id": str(line.product_id),
        "name": line.name,
        "sku": line.sku,
        "hsn_code": line.hsn_code,
        "quantity": _money(line.quantity),
        "rate": _money(line.rate),
        "gst_percent": _money(line.gst_percent),
        "taxable": _money(line.taxable),
        "cgst": _money(line.cgst),
        "sgst": _money(line.sgst),
        "igst": _money(line.igst),
        "line_total": _money(line.line_total),
    }


def _bill(bill: BillModel, lines: list[BillLineModel]) -> dict:
    return {
        "id": str(bill.id),
        "status": bill.status,
        "number": bill.number,
        "customer_id": None if bill.customer_id is None else str(bill.customer_id),
        "customer_name": bill.customer_name,
        "seller_name": bill.seller_name,
        "seller_address": bill.seller_address,
        "seller_state": bill.seller_state,
        "seller_phone": bill.seller_phone,
        "seller_gstin": bill.seller_gstin,
        "seller_terms": bill.seller_terms,
        "customer_phone": bill.customer_phone,
        "customer_address": bill.customer_address,
        "customer_state": bill.customer_state,
        "customer_gstin": bill.customer_gstin,
        "subtotal": _money(bill.subtotal),
        "tax_total": _money(bill.tax_total),
        "round_off": _money(bill.round_off),
        "grand_total": _money(bill.grand_total),
        "lines": [_line(line) for line in lines],
    }


def _summary(bill: BillModel) -> dict:
    return {
        "id": str(bill.id),
        "status": bill.status,
        "number": bill.number,
        "customer_name": bill.customer_name,
        "grand_total": _money(bill.grand_total),
    }


def _session(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


def _inventory(request: Request) -> InventoryClient:
    return request.app.state.inventory


def _error(exc: BillingError) -> HTTPException:
    missing = exc.message in {"bill was not found", "purchase was not found"}
    return HTTPException(status_code=404 if missing else 422, detail=exc.message)


@router.get("/profile")
async def read_profile(request: Request, tenant: UUID = Depends(get_tenant_id)) -> dict:
    async with _session(request)() as session:
        return _profile(await get_profile(session, tenant))


@router.put("/profile")
async def write_profile(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            return _profile(await save_profile(session, tenant, body.model_dump()))
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/gst-rates")
async def read_rates(request: Request, tenant: UUID = Depends(get_tenant_id)) -> dict:
    async with _session(request)() as session:
        rates = await list_rates(session, tenant)
    return {"data": [{"id": str(rate.id), "percent": _money(rate.percent)} for rate in rates]}


@router.post("/gst-rates", status_code=201)
async def create_rate(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            rate: GstRateModel = await add_rate(session, tenant, body.model_dump())
        return {"id": str(rate.id), "percent": _money(rate.percent)}
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/customers")
async def read_customers(
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
    q: str | None = Query(default=None, max_length=200),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    async with _session(request)() as session:
        customers, total = await list_customers(session, tenant, q, offset, limit)
        due = await outstanding_for(session, tenant, [customer.id for customer in customers])
    cleaned = (q or "").strip()
    return {
        "data": [
            _customer(customer, due.get(customer.id, Decimal("0"))) for customer in customers
        ],
        "meta": {
            "offset": offset if cleaned else 0,
            "limit": limit if cleaned else len(customers),
            "total": total,
        },
    }


@router.post("/customers", status_code=201)
async def create_customer(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            customer = await add_customer(session, tenant, body.model_dump())
        return _customer(customer, Decimal("0"))
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/customers/{customer_id}")
async def read_customer(
    customer_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            customer = await get_customer(session, tenant, customer_id)
            due = await outstanding_for(session, tenant, [customer.id])
        return _customer(customer, due.get(customer.id, Decimal("0")))
    except BillingError as exc:
        raise _error(exc) from exc


@router.put("/customers/{customer_id}")
async def save_customer(
    customer_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            customer = await update_customer(session, tenant, customer_id, body.model_dump())
            due = await outstanding_for(session, tenant, [customer.id])
        return _customer(customer, due.get(customer.id, Decimal("0")))
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/bills")
async def read_bills(
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
    q: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=16),
    date_from: str | None = Query(default=None, max_length=10),
    date_to: str | None = Query(default=None, max_length=10),
) -> dict:
    try:
        async with _session(request)() as session:
            bills = await list_bills(session, tenant, q, status, date_from, date_to)
        return {"data": [_summary(bill) for bill in bills]}
    except BillingError as exc:
        raise _error(exc) from exc


@router.post("/bills", status_code=201)
async def create_one(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_bill(request, tenant, None, body.model_dump(), create_bill)


@router.post("/bills/preview")
async def preview_one(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            return await preview_bill(session, _inventory(request), tenant, body.model_dump())
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/bills/{bill_id}")
async def read_one(bill_id: UUID, request: Request, tenant: UUID = Depends(get_tenant_id)) -> dict:
    try:
        async with _session(request)() as session:
            bill = await get_bill(session, tenant, bill_id)
            return await _full_bill(session, bill)
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/bills/{bill_id}/pdf")
async def read_bill_pdf(
    bill_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> Response:
    try:
        async with _session(request)() as session:
            bill = await get_bill(session, tenant, bill_id)
            if bill.status not in {"confirmed", "cancelled"}:
                raise BillingError("approve the bill before downloading the invoice")
            lines = await bill_lines(session, bill.id)
            pays = await payments_for(session, bill.id)
            notes = await credit_notes_for(session, bill.id)
            pdf = render_invoice(bill, lines, pays, notes)
            filename = _pdf_name(bill.number)
    except BillingError as exc:
        raise _error(exc) from exc
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _pdf_name(number: str | None) -> str:
    raw = number or "invoice"
    safe = "".join(char for char in raw if char.isalnum() or char in "-_")
    return f"{safe or 'invoice'}.pdf"


@router.put("/bills/{bill_id}")
async def replace_one(
    bill_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_bill(request, tenant, bill_id, body.model_dump(), update_bill)


@router.post("/bills/{bill_id}/approve")
async def approve_one(
    bill_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_bill(request, tenant, bill_id, {}, approve_bill)


@router.post("/bills/{bill_id}/cancel")
async def cancel_one(
    bill_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_bill(request, tenant, bill_id, {}, cancel_bill)


def _customer(customer: CustomerModel, due: Decimal) -> dict:
    return {
        "id": str(customer.id),
        "name": customer.name,
        "phone": customer.phone,
        "address": customer.address,
        "state": customer.state,
        "gstin": customer.gstin,
        "outstanding": _money(due),
    }


async def _run_bill(
    request: Request,
    tenant: UUID,
    bill_id: UUID | None,
    body: dict,
    action,
) -> dict:
    try:
        async with _session(request)() as session:
            if bill_id is None:
                bill = await action(session, _inventory(request), tenant, body)
            elif body:
                bill = await action(session, _inventory(request), tenant, bill_id, body)
            else:
                bill = await action(session, _inventory(request), tenant, bill_id)
            return await _full_bill(session, bill)
    except BillingError as exc:
        raise _error(exc) from exc


async def _full_bill(session, bill: BillModel) -> dict:
    lines = await bill_lines(session, bill.id)
    pays = await payments_for(session, bill.id)
    notes = await credit_notes_for(session, bill.id)
    returned = await returned_by_line(session, bill.id)
    paid = sum((row.amount for row in pays), Decimal("0"))
    credited = sum((row.grand_total for row in notes), Decimal("0"))
    payload = _bill(bill, lines)
    for line in payload["lines"]:
        line["returned_quantity"] = _money(returned.get(UUID(line["id"]), Decimal("0")))
    payload["payments"] = [
        {
            "id": str(row.id),
            "method": row.method,
            "amount": _money(row.amount),
            "reference": row.reference,
            "note": row.note,
        }
        for row in pays
    ]
    payload["credit_notes"] = [
        {"id": str(row.id), "number": row.number, "grand_total": _money(row.grand_total)}
        for row in notes
    ]
    payload["paid_total"] = _money(paid)
    payload["credited_total"] = _money(credited)
    payload["balance"] = _money(balance_of(bill.grand_total, paid, credited, bill.status))
    return payload


@router.post("/bills/{bill_id}/payments", status_code=201)
async def create_payment(
    bill_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            await add_payment(session, tenant, bill_id, body.model_dump())
            bill = await get_bill(session, tenant, bill_id)
            return await _full_bill(session, bill)
    except BillingError as exc:
        raise _error(exc) from exc


@router.post("/bills/{bill_id}/credit-notes", status_code=201)
async def create_credit(
    bill_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            note = await issue_credit_note(
                session, _inventory(request), tenant, bill_id, body.model_dump()
            )
            rows = await credit_lines(session, note.id)
        return _credit(note, rows)
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/suppliers")
async def read_suppliers(
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
    q: str | None = Query(default=None, max_length=200),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    async with _session(request)() as session:
        suppliers, total = await list_suppliers(session, tenant, q, offset, limit)
    cleaned = (q or "").strip()
    return {
        "data": [_supplier(row) for row in suppliers],
        "meta": {
            "offset": offset if cleaned else 0,
            "limit": limit if cleaned else len(suppliers),
            "total": total,
        },
    }


@router.post("/suppliers", status_code=201)
async def create_supplier(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            return _supplier(await add_supplier(session, tenant, body.model_dump()))
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/suppliers/{supplier_id}")
async def read_supplier(
    supplier_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            supplier = await get_supplier(session, tenant, supplier_id)
        return _supplier(supplier)
    except BillingError as exc:
        raise _error(exc) from exc


@router.put("/suppliers/{supplier_id}")
async def save_supplier(
    supplier_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            supplier = await update_supplier(session, tenant, supplier_id, body.model_dump())
        return _supplier(supplier)
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/purchases")
async def read_purchases(request: Request, tenant: UUID = Depends(get_tenant_id)) -> dict:
    async with _session(request)() as session:
        rows = await list_purchases(session, tenant)
    return {"data": [_purchase_summary(row) for row in rows]}


@router.post("/purchases", status_code=201)
async def create_one_purchase(
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_purchase(request, tenant, None, body.model_dump(), create_purchase)


@router.get("/purchases/{purchase_id}")
async def read_purchase(
    purchase_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    try:
        async with _session(request)() as session:
            purchase = await get_purchase(session, tenant, purchase_id)
            lines = await purchase_lines(session, purchase.id)
        return _purchase(purchase, lines)
    except BillingError as exc:
        raise _error(exc) from exc


@router.put("/purchases/{purchase_id}")
async def replace_purchase(
    purchase_id: UUID,
    body: Payload,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_purchase(request, tenant, purchase_id, body.model_dump(), update_purchase)


@router.post("/purchases/{purchase_id}/confirm")
async def confirm_one_purchase(
    purchase_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_purchase(request, tenant, purchase_id, {}, confirm_purchase)


@router.post("/purchases/{purchase_id}/cancel")
async def cancel_one_purchase(
    purchase_id: UUID,
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
) -> dict:
    return await _run_purchase(request, tenant, purchase_id, {}, cancel_purchase)


@router.get("/reports/day")
async def read_day(
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
    date: str | None = Query(default=None, max_length=10),
) -> dict:
    try:
        async with _session(request)() as session:
            book = await day_book(session, tenant, date)
            note_bills = {}
            for note in book["notes"]:
                bill = await get_bill(session, tenant, note.bill_id)
                note_bills[note.id] = bill
        start = book["start"]
        taxable = sum((bill.subtotal for bill in book["bills"]), Decimal("0"))
        tax_total = sum((bill.tax_total for bill in book["bills"]), Decimal("0"))
        grand = sum((bill.grand_total for bill in book["bills"]), Decimal("0"))
        credit_grand = sum((note.grand_total for note in book["notes"]), Decimal("0"))
        return {
            "date": start.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "bills": [
                {
                    "id": str(bill.id),
                    "number": bill.number,
                    "customer_name": bill.customer_name,
                    "taxable": _money(bill.subtotal),
                    "tax_total": _money(bill.tax_total),
                    "grand_total": _money(bill.grand_total),
                }
                for bill in book["bills"]
            ],
            "credits": [
                {
                    "id": str(note.id),
                    "number": note.number,
                    "customer_name": note_bills[note.id].customer_name,
                    "grand_total": _money(note.grand_total),
                }
                for note in book["notes"]
            ],
            "taxable": _money(taxable),
            "tax_total": _money(tax_total),
            "grand_total": _money(grand),
            "credit_total": _money(credit_grand),
        }
    except BillingError as exc:
        raise _error(exc) from exc


@router.get("/reports/gst")
async def read_gst(
    request: Request,
    tenant: UUID = Depends(get_tenant_id),
    month: str | None = Query(default=None, max_length=7),
) -> dict:
    try:
        async with _session(request)() as session:
            summary = await gst_summary(session, tenant, month)
        return {key: _money(value) if key != "month" else value for key, value in summary.items()}
    except BillingError as exc:
        raise _error(exc) from exc


def _supplier(supplier: SupplierModel) -> dict:
    return {
        "id": str(supplier.id),
        "name": supplier.name,
        "phone": supplier.phone,
        "address": supplier.address,
        "state": supplier.state,
        "gstin": supplier.gstin,
    }


def _purchase_summary(purchase: PurchaseModel) -> dict:
    return {
        "id": str(purchase.id),
        "status": purchase.status,
        "number": purchase.number,
        "supplier_name": purchase.supplier_name,
        "subtotal": _money(purchase.subtotal),
    }


def _purchase(purchase: PurchaseModel, lines: list[PurchaseLineModel]) -> dict:
    return {
        **_purchase_summary(purchase),
        "supplier_id": None if purchase.supplier_id is None else str(purchase.supplier_id),
        "supplier_phone": purchase.supplier_phone,
        "supplier_address": purchase.supplier_address,
        "supplier_state": purchase.supplier_state,
        "supplier_gstin": purchase.supplier_gstin,
        "lines": [
            {
                "id": str(line.id),
                "product_id": str(line.product_id),
                "name": line.name,
                "sku": line.sku,
                "quantity": _money(line.quantity),
                "rate": _money(line.rate),
                "line_total": _money(line.line_total),
            }
            for line in lines
        ],
    }


def _credit(note: CreditNoteModel, lines: list) -> dict:
    return {
        "id": str(note.id),
        "bill_id": str(note.bill_id),
        "status": note.status,
        "number": note.number,
        "subtotal": _money(note.subtotal),
        "tax_total": _money(note.tax_total),
        "grand_total": _money(note.grand_total),
        "lines": [
            {
                "id": str(line.id),
                "name": line.name,
                "sku": line.sku,
                "quantity": _money(line.quantity),
                "line_total": _money(line.line_total),
            }
            for line in lines
        ],
    }


async def _run_purchase(
    request: Request,
    tenant: UUID,
    purchase_id: UUID | None,
    body: dict,
    action,
) -> dict:
    try:
        async with _session(request)() as session:
            if purchase_id is None:
                purchase = await action(session, _inventory(request), tenant, body)
            elif body:
                purchase = await action(session, _inventory(request), tenant, purchase_id, body)
            else:
                purchase = await action(session, _inventory(request), tenant, purchase_id)
            lines = await purchase_lines(session, purchase.id)
        return _purchase(purchase, lines)
    except BillingError as exc:
        raise _error(exc) from exc
