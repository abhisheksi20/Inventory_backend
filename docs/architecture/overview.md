# Service boundaries

The browser talks only to the API gateway over HTTP. The gateway talks to the inventory service over gRPC for the catalog and for sales. Billing calls inventory over HTTP for a confirmed purchase, a cancelled purchase, and a credit note. Protobuf packages under `packages/contracts/protobuf` are the contract. Python stubs are generated into `packages/contracts/generated`.

Each service will own one database. Today only `inventory_db` is used. `identity_db`, `organization_db`, and `import_db` exist so later services do not share tables or query another service's schema.

## Tenant

Inventory rows are stored with `tenant_id`. The inventory service reads that id from gRPC metadata (`x-tenant-id`) and applies it to every query. It does not accept a tenant from the REST query string.

Until the identity and organization services exist, the gateway is the only component allowed to set that metadata, and only from `DEV_TENANT_ID` when `DEV_AUTH_MODE=true`. A request header cannot override it.

## Stock

`products.current_stock` and `products.opening_stock` are the quantities shown on the product list. Opening stock, a reviewed supplier bill, a confirmed purchase, a cancelled purchase, an approved sale, a credit note, and a stock count each write a row in `inventory_movements`. Approving a bill reduces tracked stock once. Cancelling that bill restores it once. A confirmed purchase increases stock once. A credit note restores only the returned quantity.

SKU uniqueness is `(tenant_id, sku)` for active and archived products. An optional barcode is unique per tenant when it is present. Duplicate barcodes across tenants are allowed.

## Money

Prices and quantities use `NUMERIC(18, 4)`, Python `Decimal`, and decimal strings on the wire.
