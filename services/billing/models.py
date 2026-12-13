from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SellerProfileModel(Base):
    __tablename__ = "billing_profiles"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    legal_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, default="IN")
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")
    invoice_prefix: Mapped[str] = mapped_column(String(16), nullable=False, default="INV")
    terms: Mapped[str] = mapped_column(Text, nullable=False, default="")
    next_number: Mapped[int] = mapped_column(nullable=False, default=1)
    next_purchase_number: Mapped[int] = mapped_column(nullable=False, default=1)
    next_credit_number: Mapped[int] = mapped_column(nullable=False, default=1)


class GstRateModel(Base):
    __tablename__ = "billing_gst_rates"
    __table_args__ = (UniqueConstraint("tenant_id", "percent", name="uq_billing_gst_rates"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)


class CountryGstRateModel(Base):
    __tablename__ = "billing_country_gst_rates"
    __table_args__ = (
        UniqueConstraint("country_code", "percent", name="uq_billing_country_gst_rates"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, index=True)
    percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    sort_order: Mapped[int] = mapped_column(nullable=False, default=0)


class CustomerModel(Base):
    __tablename__ = "billing_customers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")


class BillModel(Base):
    __tablename__ = "billing_bills"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    seller_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    seller_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    seller_state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    seller_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    seller_gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")
    seller_terms: Mapped[str] = mapped_column(Text, nullable=False, default="")
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    customer_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    customer_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    customer_state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    customer_gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    round_off: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    grand_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BillLineModel(Base):
    __tablename__ = "billing_bill_lines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    bill_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("billing_bills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    gst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    sort_order: Mapped[int] = mapped_column(nullable=False)


class PaymentModel(Base):
    __tablename__ = "billing_payments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    bill_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("billing_bills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reference: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SupplierModel(Base):
    __tablename__ = "billing_suppliers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")


class PurchaseModel(Base):
    __tablename__ = "billing_purchases"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    supplier_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    supplier_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    supplier_state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False, default="")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PurchaseLineModel(Base):
    __tablename__ = "billing_purchase_lines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    purchase_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("billing_purchases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    sort_order: Mapped[int] = mapped_column(nullable=False)


class CreditNoteModel(Base):
    __tablename__ = "billing_credit_notes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    bill_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("billing_bills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    round_off: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    grand_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CreditNoteLineModel(Base):
    __tablename__ = "billing_credit_note_lines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    credit_note_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("billing_credit_notes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bill_line_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    gst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    sort_order: Mapped[int] = mapped_column(nullable=False)
