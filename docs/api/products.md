# Product list

`GET /api/v1/inventory/products`

Query parameters:

- `page` — 1-based, default 1
- `page_size` — 1 to 100, default 20
- `search` — matches name, SKU, or barcode. `%` and `_` are literal.
- `category_id` — optional UUID
- `status` — `active` (default), `archived`, or `all`
- `sort_by` — `name`, `sku`, `created_at`, `updated_at`, `current_stock`, `selling_price`
- `sort_order` — `asc` or `desc`

Success:

```json
{
  "data": [],
  "meta": {"page": 1, "page_size": 20, "total": 0}
}
```

Prices and quantities are decimal strings with four places. `created_at` and `updated_at` are ISO-8601 timestamps.

Error:

```json
{
  "error": {"code": "VALIDATION_ERROR", "message": "Request validation failed", "details": []}
}
```

The response does not include `tenant_id`. The gateway chooses the tenant.

## Create a product

`POST /api/v1/inventory/products`

```json
{
  "name": "Blue Pen",
  "sku": "SKU-PEN-001",
  "barcode": null,
  "description": null,
  "category_id": null,
  "unit_id": null,
  "purchase_price": "5.0000",
  "selling_price": "12.0000",
  "opening_stock": "20.0000",
  "low_stock_threshold": "2.0000",
  "track_inventory": true
}
```

Prices and quantities are non-negative decimal strings with at most four decimal places. A duplicate SKU or barcode for the tenant returns 409. The response is one product object, without `tenant_id`. When `track_inventory` is true, the service writes an opening movement for `opening_stock` in the same transaction.

## Read and update a product

`GET /api/v1/inventory/products/{id}` returns that product for the gateway tenant.

`PUT /api/v1/inventory/products/{id}` accepts the same body as create and returns the updated product. A change to opening stock moves current stock by the same amount. Turning tracking on records an opening movement when the product does not already have one. A missing product returns 422. A duplicate SKU or barcode returns 409.

## Categories and units

`GET /api/v1/inventory/categories` returns `{ "data": [{ "id", "name" }] }`.

`GET /api/v1/inventory/units` returns `{ "data": [{ "id", "name", "symbol" }] }`.

Both lists contain only rows for the gateway tenant.

`POST /api/v1/inventory/categories` with `{ "name" }` creates a category for the gateway tenant. A duplicate name returns 409. The response is `{ "id", "name" }`.

`GET /api/v1/inventory/tags` returns `{ "data": [{ "id", "name" }] }`.

`POST /api/v1/inventory/tags` with `{ "name" }` creates a tag. A duplicate name returns 409.

### Single-product create and update (application)

The product form and `POST` / `PUT` `/api/v1/inventory/products` use `category_id` and `unit_id` (UUIDs, or null). Categories, units, and tags must already exist for the gateway tenant before you link them (create categories with `POST /categories`, and tags with `POST /tags`). Bulk spreadsheet import does not use these fields; it uses name columns instead (see **Bulk import** below).

Create and update also accept `note` and `tag_ids`. A category, unit, or tag from another tenant is a validation error. Product objects include `note`, `tags`, and `media`. Each media item is `{ "id", "content_type", "url" }` where `url` is `/api/v1/inventory/media/{id}`.

`POST /api/v1/inventory/products/{id}/media` accepts one JPEG, PNG, or WebP file, at most 5 MB, and returns the image immediately. A product can have 5 images. New images are stored in Cloudinary. `GET /api/v1/inventory/media/{id}` returns the file, or redirects to Cloudinary, after the gateway checks the tenant. The browser does not send a tenant id.

## Bulk import

Spreadsheet import is separate from single-product create. It does not accept `category_id`, `unit_id`, or `tag_ids`.

`GET /api/v1/inventory/imports/sample` returns the template as `product-import-sample.csv` (`text/csv`). The first row lists the supported columns; edit the sample rows or add your own, then upload with `POST /api/v1/inventory/imports`.

`POST /api/v1/inventory/imports` accepts one Excel workbook or UTF-8 CSV, at most 5 MB and 5000 products. The first row must include `name` and `sku`. Optional columns are `barcode`, `description`, `note`, `category`, `unit`, `purchase_price`, `selling_price`, `opening_stock`, `low_stock_threshold`, and `track_inventory`.

- **`category`** — optional text. Matched case-insensitively to an existing category name for the gateway tenant. If the cell is not empty and no category matches, a new category is created with that name, then the product is linked to it. Empty cells leave the product uncategorized.
- **`unit`** — optional text. Matched case-insensitively to an existing unit name or symbol. If the cell is not empty and nothing matches, the import fails for that sheet. Units are not created from the file; create units in the catalog first or leave the cell empty.

**Duplicates (bulk only):** For each row, if a product with the same **SKU** or **barcode** (when the cell is not empty) already exists for the tenant, or the same SKU or barcode appeared earlier in the file, that row is **skipped** and the rest of the import continues. This differs from `POST /products`, which returns 409 for a duplicate SKU or barcode. Other row errors (invalid unit, bad `track_inventory`, and so on) still fail the whole import.

The response is `202` with `{ "id", "status": "accepted" }`. A file that cannot be read is rejected before it is queued.

`GET /api/v1/inventory/imports/events` is a server-sent event stream for the gateway tenant. The client should open this stream before uploading the file. A finished import arrives as `event: import` with `status` `completed`, `created_count`, and `skipped_count`. A rejected sheet arrives with `status` `failed` and `message`. The queue message contains only the job id. A bad sheet is not retried. A temporary failure waits 5 seconds, then 30 seconds, then 2 minutes, and stops after 5 attempts.

## Document capture

`POST /api/v1/inventory/documents` accepts one photo (JPEG, PNG, or WebP) or a PDF, at most 5 MB. A photo is read on the server. A PDF must contain selectable text; the first three pages are used. The response is a draft, `{ "rows": [{ "name", "quantity", "purchase_price", "selling_price", "sku", "match" }] }`. `match` is `{ "id", "name", "sku" }` when the line name or code equals one active product, and null otherwise. Nothing is saved by this request.

`POST /api/v1/inventory/documents/confirm` saves the reviewed rows. Each row has `action` of `create`, `add_stock`, or `skip`. `create` inserts a product with the row quantity as opening stock. `add_stock` requires `product_id` and a quantity above zero, increases current stock, and records a purchase movement. A positive purchase or selling price on an existing product replaces that price. The response is `{ "created_count", "stocked_count" }`. The whole request is saved together, or not at all.

## Stock

`GET /api/v1/inventory/low-stock` returns active products that track stock and whose current stock is at or below the low-stock threshold.

`POST /api/v1/inventory/stock-counts` with `{ "product_id": "uuid", "counted": "12", "reason": "shelf count" }` sets current stock to the counted quantity. The product must track inventory. A count that matches current stock writes no movement. A difference writes an adjustment with the reason.