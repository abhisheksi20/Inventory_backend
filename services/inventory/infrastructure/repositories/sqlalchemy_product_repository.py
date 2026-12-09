from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from services.inventory.domain.commands.create_category import CreateCategoryCommand
from services.inventory.domain.commands.create_product import CreateProductCommand
from services.inventory.domain.commands.create_tag import CreateTagCommand
from services.inventory.domain.commands.update_product import UpdateProductCommand
from services.inventory.domain.document_capture import CaptureInstruction
from services.inventory.domain.entities.product import (
    CategorySummary,
    MediaSummary,
    MovementType,
    Product,
    ProductStatus,
    TagSummary,
    UnitSummary,
)
from services.inventory.domain.errors import ConflictError, DomainError
from services.inventory.domain.queries.list_products import (
    ListProductsQuery,
    SortField,
    SortOrder,
    StatusFilter,
)
from services.inventory.infrastructure.database.models import (
    CategoryModel,
    InventoryMovementModel,
    ProductMediaModel,
    ProductModel,
    ProductTagModel,
    StockCommitLineModel,
    StockCommitModel,
    TagModel,
    UnitModel,
)
from services.inventory.infrastructure.media.local_store import MAX_IMAGES, ImageStore


def _constraint_name(exc: BaseException) -> str:
    current: BaseException | None = exc
    for _ in range(5):
        if current is None:
            return ""
        name = getattr(current, "constraint_name", None)
        if isinstance(name, str) and name:
            return name
        current = getattr(current, "orig", None)
    match = re.search(r'constraint "([^"]+)"', str(exc))
    return match.group(1) if match else ""


def _conflict_from_integrity(exc: IntegrityError) -> ConflictError | None:
    constraint = _constraint_name(exc)
    if "barcode" in constraint:
        return ConflictError("A product with this barcode already exists")
    if "sku" in constraint:
        return ConflictError("A product with this SKU already exists")
    if "categories" in constraint:
        return ConflictError("A category with this name already exists")
    if "tags" in constraint:
        return ConflictError("A tag with this name already exists")
    return None


def _product_options() -> tuple:
    return (
        joinedload(ProductModel.category),
        joinedload(ProductModel.unit),
        selectinload(ProductModel.tag_links).selectinload(ProductTagModel.tag),
        selectinload(ProductModel.media_files),
    )


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_product(row: ProductModel) -> Product:
    category = None
    if row.category is not None:
        category = CategorySummary(id=row.category.id, name=row.category.name)
    unit = None
    if row.unit is not None:
        unit = UnitSummary(id=row.unit.id, name=row.unit.name, symbol=row.unit.symbol)
    return Product(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        sku=row.sku,
        barcode=row.barcode,
        description=row.description,
        note=row.note,
        tags=tuple(
            TagSummary(id=link.tag.id, name=link.tag.name)
            for link in sorted(row.tag_links, key=lambda item: (item.tag.name, str(item.tag.id)))
        ),
        media=tuple(
            MediaSummary(id=item.id, content_type=item.content_type)
            for item in sorted(row.media_files, key=lambda item: (item.sort_order, str(item.id)))
        ),
        category=category,
        unit=unit,
        purchase_price=row.purchase_price,
        selling_price=row.selling_price,
        opening_stock=row.opening_stock,
        current_stock=row.current_stock,
        low_stock_threshold=row.low_stock_threshold,
        track_inventory=row.track_inventory,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
        hsn_code=row.hsn_code,
        gst_rate=row.gst_rate,
    )


class SqlAlchemyProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_products(self, query: ListProductsQuery) -> tuple[list[Product], int]:
        filters = self._filters(query)
        count_stmt = select(func.count()).select_from(ProductModel).where(*filters)
        total = int(await self._session.scalar(count_stmt) or 0)

        sort_column = {
            SortField.NAME: ProductModel.name,
            SortField.SKU: ProductModel.sku,
            SortField.CREATED_AT: ProductModel.created_at,
            SortField.UPDATED_AT: ProductModel.updated_at,
            SortField.CURRENT_STOCK: ProductModel.current_stock,
            SortField.SELLING_PRICE: ProductModel.selling_price,
        }[query.sort_by]
        order = sort_column.asc() if query.sort_order == SortOrder.ASC else sort_column.desc()

        stmt = (
            select(ProductModel)
            .options(*_product_options())
            .where(*filters)
            .order_by(order, ProductModel.id.asc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        rows = (await self._session.scalars(stmt)).unique().all()
        return [_to_product(row) for row in rows], total

    async def get(self, tenant_id: UUID, product_id: UUID) -> Product:
        stmt = (
            select(ProductModel)
            .options(*_product_options())
            .where(ProductModel.id == product_id, ProductModel.tenant_id == tenant_id)
        )
        stored = await self._session.scalar(stmt)
        if stored is None:
            raise DomainError("product was not found")
        return _to_product(stored)

    async def update(self, command: UpdateProductCommand) -> Product:
        try:
            await self._apply_update(command)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            conflict = _conflict_from_integrity(exc)
            if conflict is None:
                raise
            raise conflict from exc
        except DomainError:
            await self._session.rollback()
            raise
        return await self.get(command.tenant_id, command.product_id)

    async def _apply_update(self, command: UpdateProductCommand) -> None:
        stmt = select(ProductModel).where(
            ProductModel.id == command.product_id,
            ProductModel.tenant_id == command.tenant_id,
        )
        row = await self._session.scalar(stmt)
        if row is None:
            raise DomainError("product was not found")
        await self._require_category(command.tenant_id, command.category_id)
        await self._require_unit(command.tenant_id, command.unit_id)
        updated_stock = row.current_stock + (command.opening_stock - row.opening_stock)
        if updated_stock < 0:
            raise DomainError("opening stock cannot reduce current stock below zero")
        now = datetime.now(UTC)
        row.name = command.name
        row.sku = command.sku
        row.barcode = command.barcode
        row.description = command.description
        row.note = command.note
        row.category_id = command.category_id
        row.unit_id = command.unit_id
        row.purchase_price = command.purchase_price
        row.selling_price = command.selling_price
        row.opening_stock = command.opening_stock
        row.current_stock = updated_stock
        row.low_stock_threshold = command.low_stock_threshold
        row.track_inventory = command.track_inventory
        row.hsn_code = command.hsn_code
        row.gst_rate = command.gst_rate
        row.updated_at = now
        await self._replace_tags(command.tenant_id, row.id, command.tag_ids)
        await self._sync_opening_movement(command, now)
        await self._session.flush()

    async def _replace_tags(
        self,
        tenant_id: UUID,
        product_id: UUID,
        tag_ids: tuple[UUID, ...],
    ) -> None:
        await self._session.execute(
            delete(ProductTagModel).where(
                ProductTagModel.product_id == product_id,
                ProductTagModel.tenant_id == tenant_id,
            )
        )
        await self._attach_tags(tenant_id, product_id, tag_ids)

    async def _sync_opening_movement(self, command: UpdateProductCommand, now: datetime) -> None:
        if not command.track_inventory:
            return
        movement = await self._session.scalar(
            select(InventoryMovementModel).where(
                InventoryMovementModel.product_id == command.product_id,
                InventoryMovementModel.tenant_id == command.tenant_id,
                InventoryMovementModel.movement_type == MovementType.OPENING,
            )
        )
        if movement is None:
            self._session.add(
                InventoryMovementModel(
                    id=uuid4(),
                    tenant_id=command.tenant_id,
                    product_id=command.product_id,
                    movement_type=MovementType.OPENING,
                    quantity_delta=command.opening_stock,
                    created_at=now,
                    updated_at=now,
                )
            )
            return
        movement.quantity_delta = command.opening_stock
        movement.updated_at = now

    async def add(self, command: CreateProductCommand) -> Product:
        try:
            product_id = await self._stage_product(command)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            conflict = _conflict_from_integrity(exc)
            if conflict is None:
                raise
            raise conflict from exc
        except DomainError:
            await self._session.rollback()
            raise

        stmt = (
            select(ProductModel)
            .options(*_product_options())
            .where(ProductModel.id == product_id)
        )
        stored = await self._session.scalar(stmt)
        if stored is None:
            raise DomainError("product could not be stored")
        return _to_product(stored)

    async def add_many(self, commands: list[CreateProductCommand]) -> int:
        created, _skipped = await self.add_many_from_import(commands)
        return created

    async def add_many_from_import(
        self,
        commands: list[CreateProductCommand],
    ) -> tuple[int, int]:
        if not commands:
            raise DomainError("spreadsheet has no products")
        tenant_id = commands[0].tenant_id
        existing_skus, existing_barcodes = await self._product_identity_keys(tenant_id)
        seen_skus: set[str] = set()
        seen_barcodes: set[str] = set()
        created = 0
        skipped = 0
        try:
            for command in commands:
                if command.tenant_id != tenant_id:
                    raise DomainError("import batch tenant mismatch")
                sku_key = command.sku.casefold()
                if sku_key in existing_skus or sku_key in seen_skus:
                    skipped += 1
                    continue
                barcode_key = command.barcode.casefold() if command.barcode else None
                if barcode_key is not None and (
                    barcode_key in existing_barcodes or barcode_key in seen_barcodes
                ):
                    skipped += 1
                    continue
                async with self._session.begin_nested():
                    try:
                        await self._stage_product(command)
                    except IntegrityError as exc:
                        conflict = _conflict_from_integrity(exc)
                        if conflict is None:
                            raise
                        skipped += 1
                        continue
                seen_skus.add(sku_key)
                if barcode_key is not None:
                    seen_barcodes.add(barcode_key)
                created += 1
        except DomainError:
            await self._session.rollback()
            raise
        await self._session.commit()
        return created, skipped

    async def _product_identity_keys(self, tenant_id: UUID) -> tuple[set[str], set[str]]:
        stmt = select(ProductModel.sku, ProductModel.barcode).where(
            ProductModel.tenant_id == tenant_id,
        )
        rows = (await self._session.execute(stmt)).all()
        skus = {row[0].casefold() for row in rows}
        barcodes = {row[1].casefold() for row in rows if row[1]}
        return skus, barcodes

    async def list_active_names(self, tenant_id: UUID) -> list[tuple[UUID, str, str]]:
        stmt = select(ProductModel.id, ProductModel.name, ProductModel.sku).where(
            ProductModel.tenant_id == tenant_id,
            ProductModel.status == ProductStatus.ACTIVE,
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1], row[2]) for row in rows]

    async def record_sale(
        self,
        tenant_id: UUID,
        bill_id: UUID,
        lines: list[tuple[UUID, Decimal]],
    ) -> bool:
        return await self._commit_stock(tenant_id, bill_id, "sale", lines)

    async def record_purchase(
        self,
        tenant_id: UUID,
        purchase_id: UUID,
        lines: list[tuple[UUID, Decimal, Decimal]],
    ) -> bool:
        prices = {product_id: price for product_id, _quantity, price in lines if price > 0}
        quantities = [(product_id, quantity) for product_id, quantity, _price in lines]
        return await self._commit_stock(tenant_id, purchase_id, "purchase", quantities, prices)

    async def restore_purchase(self, tenant_id: UUID, purchase_id: UUID) -> bool:
        existing = await self._find_commit(tenant_id, purchase_id, "purchase_restore")
        if existing is not None:
            return False
        purchase = await self._find_commit(tenant_id, purchase_id, "purchase")
        if purchase is None:
            raise DomainError("this purchase has no stock movement")
        stored = (
            await self._session.scalars(
                select(StockCommitLineModel).where(StockCommitLineModel.commit_id == purchase.id)
            )
        ).all()
        lines = [(row.product_id, row.quantity) for row in stored]
        return await self._commit_stock(tenant_id, purchase_id, "purchase_restore", lines)

    async def record_return(
        self,
        tenant_id: UUID,
        return_id: UUID,
        lines: list[tuple[UUID, Decimal]],
    ) -> bool:
        return await self._commit_stock(tenant_id, return_id, "return", lines)

    async def count_stock(
        self,
        tenant_id: UUID,
        product_id: UUID,
        counted: Decimal,
        reason: str,
    ) -> tuple[Decimal, Decimal]:
        if counted < 0:
            raise DomainError("counted quantity must be at least 0")
        now = datetime.now(UTC)
        try:
            product = await self._session.scalar(
                select(ProductModel)
                .where(ProductModel.id == product_id, ProductModel.tenant_id == tenant_id)
                .with_for_update()
            )
            if product is None:
                raise DomainError("product was not found")
            if product.status != ProductStatus.ACTIVE:
                raise DomainError("product is archived")
            if not product.track_inventory:
                raise DomainError(f"{product.name} does not track inventory")
            previous = product.current_stock
            delta = counted - previous
            if delta != 0:
                product.current_stock = counted
                product.updated_at = now
                self._session.add(
                    InventoryMovementModel(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        product_id=product.id,
                        movement_type=MovementType.ADJUSTMENT,
                        quantity_delta=delta,
                        reason=reason,
                        created_at=now,
                        updated_at=now,
                    )
                )
            await self._session.commit()
        except DomainError:
            await self._session.rollback()
            raise
        return previous, delta

    async def list_low_stock(self, tenant_id: UUID) -> list[ProductModel]:
        rows = (
            await self._session.scalars(
                select(ProductModel)
                .where(
                    ProductModel.tenant_id == tenant_id,
                    ProductModel.status == ProductStatus.ACTIVE,
                    ProductModel.track_inventory.is_(True),
                    ProductModel.current_stock <= ProductModel.low_stock_threshold,
                )
                .order_by(ProductModel.name)
            )
        ).all()
        return list(rows)

    async def restore_sale(self, tenant_id: UUID, bill_id: UUID) -> bool:
        existing = await self._find_commit(tenant_id, bill_id, "restore")
        if existing is not None:
            return False
        sale = await self._find_commit(tenant_id, bill_id, "sale")
        if sale is None:
            raise DomainError("this bill has no stock movement")
        stored = (
            await self._session.scalars(
                select(StockCommitLineModel).where(StockCommitLineModel.commit_id == sale.id)
            )
        ).all()
        lines = [(row.product_id, row.quantity) for row in stored]
        return await self._commit_stock(tenant_id, bill_id, "restore", lines)

    async def _find_commit(
        self,
        tenant_id: UUID,
        bill_id: UUID,
        action: str,
    ) -> StockCommitModel | None:
        return await self._session.scalar(
            select(StockCommitModel).where(
                StockCommitModel.tenant_id == tenant_id,
                StockCommitModel.bill_id == bill_id,
                StockCommitModel.action == action,
            )
        )

    async def _commit_stock(
        self,
        tenant_id: UUID,
        bill_id: UUID,
        action: str,
        lines: list[tuple[UUID, Decimal]],
        prices: dict[UUID, Decimal] | None = None,
    ) -> bool:
        if await self._find_commit(tenant_id, bill_id, action) is not None:
            return False
        merged: dict[UUID, Decimal] = {}
        for product_id, quantity in lines:
            if quantity <= 0:
                raise DomainError("quantity must be greater than 0")
            merged[product_id] = merged.get(product_id, Decimal("0")) + quantity
        now = datetime.now(UTC)
        commit = StockCommitModel(
            id=uuid4(),
            tenant_id=tenant_id,
            bill_id=bill_id,
            action=action,
            created_at=now,
        )
        self._session.add(commit)
        try:
            for product_id, quantity in merged.items():
                product = await self._session.scalar(
                    select(ProductModel)
                    .where(ProductModel.id == product_id, ProductModel.tenant_id == tenant_id)
                    .with_for_update()
                )
                if product is None:
                    raise DomainError("product was not found")
                if product.status != ProductStatus.ACTIVE:
                    raise DomainError("product is archived")
                tracked = product.track_inventory
                if tracked:
                    outgoing = action in {"sale", "purchase_restore"}
                    if outgoing and product.current_stock < quantity:
                        raise DomainError(f"{product.name} does not have enough stock")
                    delta = -quantity if outgoing else quantity
                    if action == "sale":
                        movement = MovementType.SALE
                    elif action == "purchase":
                        movement = MovementType.PURCHASE
                    else:
                        movement = MovementType.ADJUSTMENT
                    product.current_stock = product.current_stock + delta
                    if action == "purchase" and prices and prices.get(product_id, Decimal("0")) > 0:
                        product.purchase_price = prices[product_id]
                    product.updated_at = now
                    self._session.add(
                        InventoryMovementModel(
                            id=uuid4(),
                            tenant_id=tenant_id,
                            product_id=product.id,
                            movement_type=movement,
                            quantity_delta=delta,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                self._session.add(
                    StockCommitLineModel(
                        commit_id=commit.id,
                        product_id=product.id,
                        quantity=quantity,
                        tracked=tracked,
                    )
                )
            await self._session.commit()
        except DomainError:
            await self._session.rollback()
            raise
        return True

    async def apply_capture(
        self,
        tenant_id: UUID,
        rows: list[CaptureInstruction],
    ) -> tuple[int, int]:
        created = 0
        stocked = 0
        try:
            for row in rows:
                if row.action == "skip":
                    continue
                if row.action == "create":
                    await self._stage_product(
                        CreateProductCommand(
                            tenant_id=tenant_id,
                            name=row.name,
                            sku=row.sku,
                            barcode=None,
                            description=None,
                            category_id=None,
                            unit_id=None,
                            purchase_price=row.purchase_price,
                            selling_price=row.selling_price,
                            opening_stock=row.quantity,
                            low_stock_threshold=Decimal("0"),
                            track_inventory=True,
                        )
                    )
                    created += 1
                    continue
                await self._receive_stock(tenant_id, row)
                stocked += 1
            if created == 0 and stocked == 0:
                raise DomainError("choose at least one row")
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            conflict = _conflict_from_integrity(exc)
            if conflict is None:
                raise
            raise conflict from exc
        except DomainError:
            await self._session.rollback()
            raise
        return created, stocked

    async def _receive_stock(self, tenant_id: UUID, row: CaptureInstruction) -> None:
        if row.product_id is None:
            raise DomainError("product is required")
        product = await self._session.get(ProductModel, row.product_id)
        if product is None or product.tenant_id != tenant_id:
            raise DomainError("product was not found")
        if product.status != ProductStatus.ACTIVE:
            raise DomainError("product is archived")
        if not product.track_inventory:
            raise DomainError(f"{product.name} does not track inventory")
        if row.quantity <= 0:
            raise DomainError("quantity must be greater than 0")
        now = datetime.now(UTC)
        product.current_stock = product.current_stock + row.quantity
        if row.purchase_price > 0:
            product.purchase_price = row.purchase_price
        if row.selling_price > 0:
            product.selling_price = row.selling_price
        product.updated_at = now
        self._session.add(
            InventoryMovementModel(
                id=uuid4(),
                tenant_id=tenant_id,
                product_id=product.id,
                movement_type=MovementType.PURCHASE,
                quantity_delta=row.quantity,
                created_at=now,
                updated_at=now,
            )
        )
        await self._session.flush()

    async def _stage_product(self, command: CreateProductCommand) -> UUID:
        await self._require_category(command.tenant_id, command.category_id)
        await self._require_unit(command.tenant_id, command.unit_id)
        now = datetime.now(UTC)
        product_id = uuid4()
        self._session.add(
            ProductModel(
                id=product_id,
                tenant_id=command.tenant_id,
                name=command.name,
                sku=command.sku,
                barcode=command.barcode,
                description=command.description,
                note=command.note,
                category_id=command.category_id,
                unit_id=command.unit_id,
                purchase_price=command.purchase_price,
                selling_price=command.selling_price,
                opening_stock=command.opening_stock,
                current_stock=command.opening_stock,
                low_stock_threshold=command.low_stock_threshold,
                track_inventory=command.track_inventory,
                hsn_code=command.hsn_code,
                gst_rate=command.gst_rate,
                status=ProductStatus.ACTIVE,
                created_at=now,
                updated_at=now,
            )
        )
        await self._session.flush()
        await self._attach_tags(command.tenant_id, product_id, command.tag_ids)
        if command.track_inventory:
            self._session.add(
                InventoryMovementModel(
                    id=uuid4(),
                    tenant_id=command.tenant_id,
                    product_id=product_id,
                    movement_type=MovementType.OPENING,
                    quantity_delta=command.opening_stock,
                    created_at=now,
                    updated_at=now,
                )
            )
        return product_id

    async def list_categories(self, tenant_id: UUID) -> list[CategorySummary]:
        stmt = (
            select(CategoryModel)
            .where(CategoryModel.tenant_id == tenant_id)
            .order_by(CategoryModel.name.asc(), CategoryModel.id.asc())
        )
        rows = (await self._session.scalars(stmt)).all()
        return [CategorySummary(id=row.id, name=row.name) for row in rows]

    async def ensure_category_names(self, tenant_id: UUID, names: list[str]) -> dict[str, UUID]:
        """Resolve category names for import; create any that are missing for the tenant."""

        categories = {
            item.name.casefold(): item.id for item in await self.list_categories(tenant_id)
        }
        now = datetime.now(UTC)
        pending = False
        for raw in names:
            command = CreateCategoryCommand(tenant_id=tenant_id, name=raw)
            key = command.name.casefold()
            if key in categories:
                continue
            categories[key] = uuid4()
            self._session.add(
                CategoryModel(
                    id=categories[key],
                    tenant_id=tenant_id,
                    name=command.name,
                    created_at=now,
                    updated_at=now,
                )
            )
            pending = True
        if pending:
            try:
                await self._session.flush()
            except IntegrityError as exc:
                await self._session.rollback()
                conflict = _conflict_from_integrity(exc)
                if conflict is None:
                    raise
                raise conflict from exc
        return categories

    async def list_units(self, tenant_id: UUID) -> list[UnitSummary]:
        stmt = (
            select(UnitModel)
            .where(UnitModel.tenant_id == tenant_id)
            .order_by(UnitModel.name.asc(), UnitModel.id.asc())
        )
        rows = (await self._session.scalars(stmt)).all()
        return [UnitSummary(id=row.id, name=row.name, symbol=row.symbol) for row in rows]

    async def add_category(self, command: CreateCategoryCommand) -> CategorySummary:
        now = datetime.now(UTC)
        category = CategoryModel(
            id=uuid4(),
            tenant_id=command.tenant_id,
            name=command.name,
            created_at=now,
            updated_at=now,
        )
        try:
            self._session.add(category)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            conflict = _conflict_from_integrity(exc)
            if conflict is None:
                raise
            raise conflict from exc
        return CategorySummary(id=category.id, name=category.name)

    async def add_tag(self, command: CreateTagCommand) -> TagSummary:
        now = datetime.now(UTC)
        tag = TagModel(
            id=uuid4(),
            tenant_id=command.tenant_id,
            name=command.name,
            created_at=now,
            updated_at=now,
        )
        try:
            self._session.add(tag)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            conflict = _conflict_from_integrity(exc)
            if conflict is None:
                raise
            raise conflict from exc
        return TagSummary(id=tag.id, name=tag.name)

    async def list_tags(self, tenant_id: UUID) -> list[TagSummary]:
        stmt = (
            select(TagModel)
            .where(TagModel.tenant_id == tenant_id)
            .order_by(TagModel.name.asc(), TagModel.id.asc())
        )
        rows = (await self._session.scalars(stmt)).all()
        return [TagSummary(id=row.id, name=row.name) for row in rows]

    async def assert_can_add_media(self, tenant_id: UUID, product_id: UUID) -> int:
        product = await self._session.get(ProductModel, product_id)
        if product is None or product.tenant_id != tenant_id:
            raise DomainError("product was not found")
        count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ProductMediaModel)
                .where(
                    ProductMediaModel.product_id == product_id,
                    ProductMediaModel.tenant_id == tenant_id,
                )
            )
            or 0
        )
        if count >= MAX_IMAGES:
            raise DomainError("a product can have at most 5 images")
        return count

    async def add_media(
        self,
        tenant_id: UUID,
        product_id: UUID,
        data: bytes,
        store: ImageStore,
    ) -> MediaSummary:
        count = await self.assert_can_add_media(tenant_id, product_id)
        media_id = uuid4()
        stored_name, content_type = await asyncio.to_thread(
            store.save, tenant_id, media_id, data
        )
        try:
            self._session.add(
                ProductMediaModel(
                    id=media_id,
                    tenant_id=tenant_id,
                    product_id=product_id,
                    stored_name=stored_name,
                    content_type=content_type,
                    sort_order=count,
                    created_at=datetime.now(UTC),
                )
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            await asyncio.to_thread(store.delete, stored_name)
            raise
        return MediaSummary(id=media_id, content_type=content_type)

    async def open_media(
        self,
        tenant_id: UUID,
        media_id: UUID,
        store: ImageStore,
    ) -> tuple[str, str]:
        row = await self._session.get(ProductMediaModel, media_id)
        if row is None or row.tenant_id != tenant_id:
            raise DomainError("media was not found")
        remote = store.delivery_url(row.stored_name)
        if remote is not None:
            return remote, row.content_type
        path = store.open(row.stored_name)
        return str(path), row.content_type

    async def _attach_tags(
        self,
        tenant_id: UUID,
        product_id: UUID,
        tag_ids: tuple[UUID, ...],
    ) -> None:
        if not tag_ids:
            return
        rows = (
            await self._session.scalars(
                select(TagModel).where(TagModel.id.in_(tag_ids), TagModel.tenant_id == tenant_id)
            )
        ).all()
        if len(rows) != len(tag_ids):
            raise DomainError("tag was not found")
        for tag in rows:
            self._session.add(
                ProductTagModel(product_id=product_id, tag_id=tag.id, tenant_id=tenant_id)
            )

    async def _require_category(self, tenant_id: UUID, category_id: UUID | None) -> None:
        if category_id is None:
            return
        category = await self._session.get(CategoryModel, category_id)
        if category is None or category.tenant_id != tenant_id:
            raise DomainError("category was not found")

    async def _require_unit(self, tenant_id: UUID, unit_id: UUID | None) -> None:
        if unit_id is None:
            return
        unit = await self._session.get(UnitModel, unit_id)
        if unit is None or unit.tenant_id != tenant_id:
            raise DomainError("unit was not found")

    def _filters(self, query: ListProductsQuery) -> list:
        clauses: list = [ProductModel.tenant_id == query.tenant_id]
        if query.status == StatusFilter.ACTIVE:
            clauses.append(ProductModel.status == ProductStatus.ACTIVE)
        elif query.status == StatusFilter.ARCHIVED:
            clauses.append(ProductModel.status == ProductStatus.ARCHIVED)
        if query.category_id is not None:
            clauses.append(ProductModel.category_id == query.category_id)
        if query.search:
            pattern = f"%{_escape_like(query.search)}%"
            clauses.append(
                or_(
                    ProductModel.name.ilike(pattern, escape="\\"),
                    ProductModel.sku.ilike(pattern, escape="\\"),
                    ProductModel.barcode.ilike(pattern, escape="\\"),
                )
            )
        return clauses
