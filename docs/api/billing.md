# Billing

The browser talks to the unified API on port 8000. Billing and inventory run in one process; billing loads product name, SKU, HSN, selling price, and GST percent from inventory in-process and records or restores stock through the inventory repository. Billing tables live in `inventory_db` and use their own migration history (`billing_alembic_version`).

## Seller profile

`GET /api/v1/billing/profile` and `PUT /api/v1/billing/profile`.

Fields: `legal_name`, `address`, `state`, `phone`, `country_code` (ISO 3166-1 alpha-2, default `IN`), `gstin`, `invoice_prefix`, `terms`.

An approved bill copies these fields. A later profile change leaves issued bills as they were.

## GST rates

The database holds default GST percents per country in `billing_country_gst_rates` (for example India: 0, 5, 12, 18, 28). Each tenant keeps selectable rates in `billing_gst_rates`.

`GET /api/v1/billing/gst-rates` returns `{ "data": [{ "id", "percent" }] }`. When a tenant has no rates yet, the service copies the defaults for the seller profile’s `country_code` into `billing_gst_rates`, then returns them.

`POST /api/v1/billing/gst-rates` with `{ "percent": "18" }` adds one rate. A percent is from 0 to 100 with at most two decimal places. The product stores its own percent. It does not point at a rate row.

## Customers

`GET /api/v1/billing/customers` and `POST /api/v1/billing/customers`.

`GET /api/v1/billing/customers/{id}` returns one customer with `outstanding` due.

`PUT /api/v1/billing/customers/{id}` updates the same fields as create. A missing customer returns 422.

`GET /api/v1/billing/customers?q=rama` searches name, phone, address, state, and GSTIN. Use `offset` and `limit` (default 20, max 100) to page results; the response includes `meta: { offset, limit, total }`. The bill page uses this search. The customer list omits `q` and returns every customer.

Fields: `name`, `phone`, `address`, `state`, `gstin`. Name is required. Approved bills keep the customer details copied at approval time; editing a customer does not change past bills.

## Bills

`POST /api/v1/billing/bills` creates a draft. `PUT /api/v1/billing/bills/{id}` replaces a draft.

```json
{
  "customer_id": "uuid or null",
  "lines": [
    { "product_id": "uuid", "quantity": "2", "rate": "15", "gst_percent": "18" }
  ]
}
```

A blank rate uses the product selling price. A blank GST percent uses the product percent, or 0 when the product has none. Stock does not change while the bill is a draft.

`POST /api/v1/billing/bills/{id}/approve` requires a seller name and state, a customer, and at least one line. It asks inventory to record one sale for this bill id, then stores the bill number and the copied seller, customer, HSN, quantity, rate, and tax percent. Sending approve again returns the confirmed bill and does not reduce stock again. If the stock move fails, the bill stays a draft.

The same state, or a missing state, splits the tax into CGST and SGST. A different state uses IGST for the full percent.

`POST /api/v1/billing/bills/{id}/cancel` restores that sale once and marks the bill cancelled. Cancel is refused while a confirmed credit note exists for the bill.

Bill numbers look like `INV-2026-0001`. The prefix comes from the seller profile.

`GET /api/v1/billing/bills/{id}/pdf` returns an A4 tax invoice for a confirmed or cancelled bill. A draft returns 422. The file is `application/pdf` with a download name such as `INV-2026-0002.pdf`. The invoice date is the approval time in Asia/Kolkata. A cancelled bill is marked CANCELLED.

`GET /api/v1/billing/bills` accepts `q` (bill number or customer name), `status` (`draft`, `confirmed`, or `cancelled`), `date_from`, and `date_to`. Dates are calendar days in Asia/Kolkata. `date_to` is included.

A confirmed bill includes `paid_total`, `credited_total`, `balance`, `payments`, and `credit_notes`. Each line includes `returned_quantity`. Balance is the grand total minus payments and confirmed credit notes. A draft or cancelled bill has balance 0. A customer includes `outstanding`, the sum of those balances.

## Payments

`POST /api/v1/billing/bills/{id}/payments` with `{ "method": "upi", "amount": "10", "reference": "UPI123", "note": "" }`. Method is `cash`, `upi`, `pos`, or `bank`. UPI needs a transaction id, POS needs the machine reference, and a bank payment needs its reference. Cash leaves the reference blank. The bill must be confirmed. The amount must be above zero and cannot exceed the balance. The response is the bill. The invoice lists the reference next to the payment.

## Credit notes

`POST /api/v1/billing/bills/{id}/credit-notes` with `{ "lines": [{ "bill_line_id": "uuid", "quantity": "1" }] }`. The bill must be confirmed. Quantity cannot exceed the line quantity minus what earlier notes already returned. Billing asks inventory to restore that quantity, then stores the note as `CN-2026-0001`. Tax uses the states copied onto the bill.

## Suppliers and purchases

`GET /api/v1/billing/suppliers?q=` supports `offset` and `limit` when searching, with `meta` in the response. `POST /api/v1/billing/suppliers` uses the same fields as a customer, without outstanding.

`GET /api/v1/billing/suppliers/{id}` returns one supplier. `PUT /api/v1/billing/suppliers/{id}` updates the same fields as create. A missing supplier returns 422. Confirmed purchases keep supplier details copied at confirmation time.

`POST /api/v1/billing/purchases` creates a draft. `PUT /api/v1/billing/purchases/{id}` replaces it.

```json
{
  "supplier_id": "uuid or null",
  "lines": [{ "product_id": "uuid", "quantity": "2", "rate": "10" }]
}
```

`POST /api/v1/billing/purchases/{id}/confirm` requires a supplier and at least one line. It asks inventory to receive the stock once, copies the supplier, and stores `PUR-2026-0001`. A positive rate replaces the product purchase price. `POST /api/v1/billing/purchases/{id}/cancel` removes that stock once. It fails when the goods are no longer on hand.

## Reports

`GET /api/v1/billing/reports/day?date=2026-11-23` lists confirmed bills and credit notes for that Asia/Kolkata day. Bills use `confirmed_at`. Credit notes use `created_at`.

`GET /api/v1/billing/reports/gst?month=2026-11` sums taxable value and CGST, SGST, and IGST for the month, then subtracts credit-note tax.
