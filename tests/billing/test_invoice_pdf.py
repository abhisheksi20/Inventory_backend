from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from services.billing.invoice_pdf import amount_in_words, render_invoice
from services.billing.models import BillLineModel, BillModel, CreditNoteModel, PaymentModel


def test_amount_in_words_uses_indian_groups() -> None:
    assert amount_in_words(Decimal("0")) == "Rupees zero only"
    assert amount_in_words(Decimal("17")) == "Rupees seventeen only"
    assert amount_in_words(Decimal("17.70")) == "Rupees seventeen and seventy paise only"
    assert amount_in_words(Decimal("0.05")) == "Rupees zero and five paise only"
    assert (
        amount_in_words(Decimal("1234567.50"))
        == "Rupees twelve lakh thirty four thousand five hundred sixty seven and fifty paise only"
    )
    assert amount_in_words(Decimal("10000000")) == "Rupees one crore only"


def test_render_invoice_is_a_pdf() -> None:
    bill_id = uuid4()
    tenant_id = uuid4()
    when = datetime(2026, 11, 23, 12, 12, tzinfo=UTC)
    bill = BillModel(
        id=bill_id,
        tenant_id=tenant_id,
        status="confirmed",
        number="INV-2026-0002",
        seller_name="Vyapaar Traders",
        seller_address="12 Market Road",
        seller_state="Karnataka",
        seller_phone="9988776655",
        seller_gstin="29ABCDE1234F1Z5",
        seller_terms="Goods once sold are not returned.",
        customer_name="Meera Traders",
        customer_phone="9000011111",
        customer_address="8 Lake Road",
        customer_state="Tamil Nadu",
        customer_gstin="",
        subtotal=Decimal("15.0000"),
        tax_total=Decimal("2.7000"),
        round_off=Decimal("0.0000"),
        grand_total=Decimal("17.7000"),
        confirmed_at=when,
        created_at=when,
        updated_at=when,
    )
    line = BillLineModel(
        id=uuid4(),
        bill_id=bill_id,
        product_id=uuid4(),
        name="Blue Pen",
        sku="SKU-PEN-UI-001",
        hsn_code="960810",
        quantity=Decimal("1.0000"),
        rate=Decimal("15.0000"),
        gst_percent=Decimal("18.00"),
        taxable=Decimal("15.0000"),
        cgst=Decimal("0.0000"),
        sgst=Decimal("0.0000"),
        igst=Decimal("2.7000"),
        line_total=Decimal("17.7000"),
        sort_order=0,
    )
    payment = PaymentModel(
        id=uuid4(),
        tenant_id=tenant_id,
        bill_id=bill_id,
        method="upi",
        amount=Decimal("10.0000"),
        reference="UPI1234567890",
        note="",
        created_at=when,
    )
    note = CreditNoteModel(
        id=uuid4(),
        tenant_id=tenant_id,
        bill_id=bill_id,
        status="confirmed",
        number="CN-2026-0001",
        subtotal=Decimal("15.0000"),
        tax_total=Decimal("2.7000"),
        round_off=Decimal("0.0000"),
        grand_total=Decimal("17.7000"),
        created_at=when,
    )
    pdf = render_invoice(bill, [line], [payment], [note])
    assert pdf.startswith(b"%PDF")
    assert b"INV-2026-0002" in pdf
    assert b"Tax invoice" in pdf
    assert b"UPI1234567890" in pdf


def test_cancelled_invoice_still_renders() -> None:
    when = datetime(2026, 11, 23, 12, 12, tzinfo=UTC)
    bill = BillModel(
        id=uuid4(),
        tenant_id=uuid4(),
        status="cancelled",
        number="INV-2026-0001",
        seller_name="Vyapaar Traders",
        seller_address="12 Market Road",
        seller_state="Karnataka",
        seller_phone="",
        seller_gstin="",
        seller_terms="",
        customer_name="Rama Stores",
        customer_phone="",
        customer_address="",
        customer_state="Karnataka",
        customer_gstin="",
        subtotal=Decimal("30.0000"),
        tax_total=Decimal("5.4000"),
        round_off=Decimal("0.0000"),
        grand_total=Decimal("35.4000"),
        confirmed_at=when,
        created_at=when,
        updated_at=when,
    )
    line = BillLineModel(
        id=uuid4(),
        bill_id=bill.id,
        product_id=uuid4(),
        name="Blue Pen",
        sku="SKU-PEN",
        hsn_code="960810",
        quantity=Decimal("2.0000"),
        rate=Decimal("15.0000"),
        gst_percent=Decimal("18.00"),
        taxable=Decimal("30.0000"),
        cgst=Decimal("2.7000"),
        sgst=Decimal("2.7000"),
        igst=Decimal("0.0000"),
        line_total=Decimal("35.4000"),
        sort_order=0,
    )
    pdf = render_invoice(bill, [line], [], [])
    assert pdf.startswith(b"%PDF")
    assert b"CANCELLED" in pdf
