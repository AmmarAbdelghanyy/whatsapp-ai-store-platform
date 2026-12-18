"""Products, variants and stock (SRS 4.2).

All functions act on the current store (from the store context). Stock never changes
without a matching inventory movement in the same transaction, and other changes are
written to the audit log (SRS 7.6).
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Database, violated_constraint
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.orm import ActorType
from app.modules.audit import service as audit
from app.modules.catalog import repository
from app.modules.catalog.models import InventoryReason, Product, ProductVariant
from app.modules.catalog.schemas import (
    MovementOut,
    ProductCreate,
    ProductOut,
    ProductPage,
    ProductUpdate,
    StockChange,
    StockChangeOut,
    VariantCreate,
    VariantOut,
    VariantUpdate,
)
from app.modules.stores import service as stores_service


class ProductNotFound(NotFoundError):
    code = "product_not_found"
    message = "Product not found."


class VariantNotFound(NotFoundError):
    code = "variant_not_found"
    message = "Variant not found."


class SkuTaken(ConflictError):
    code = "sku_taken"
    message = "Another variant in your store already uses this SKU."


class VariantExists(ConflictError):
    code = "variant_exists"
    message = "This product already has a variant with these options."


class ProductHasOrders(ConflictError):
    code = "product_has_orders"
    message = (
        "This product is in past orders, so it can't be deleted. "
        "Deactivate it instead to hide it from customers."
    )


class VariantHasOrders(ConflictError):
    code = "variant_has_orders"
    message = (
        "This variant is in past orders, so it can't be deleted. "
        "Deactivate it instead to hide it from customers."
    )


class LastVariant(ConflictError):
    code = "last_variant"
    message = "A product needs at least one variant. Delete the product instead."


class InsufficientStock(ConflictError):
    code = "insufficient_stock"
    message = "Stock can't go below zero."


_VARIANT_IN_ORDERS = "fk_order_items_store_id_variant_id_product_variants"
_RULES: dict[str, type[AppError]] = {
    "uq_product_variants_store_id_sku": SkuTaken,
    "uq_product_variants_product_id_options": VariantExists,
}


@contextmanager
def _database_rules(**extra: type[AppError]) -> Iterator[None]:
    """Turns broken database constraints into clear errors. The constraints decide, so two
    simultaneous requests can't both get past a check."""
    try:
        yield
    except IntegrityError as exc:
        error = {**_RULES, **extra}.get(violated_constraint(exc) or "")
        if error is None:
            raise
        raise error() from exc


def _snapshot(variant: ProductVariant) -> dict[str, Any]:
    return {"sku": variant.sku, "options": variant.options, "stock": variant.stock_quantity}


# --- Reading -----------------------------------------------------------------------


async def list_products(
    db: Database,
    *,
    search: str | None = None,
    category: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ProductPage:
    threshold = await stores_service.get_low_stock_threshold(db)
    async with db.store_transaction() as s:
        products, total = await repository.list_products(
            s, search=search, category=category, is_active=is_active, limit=limit, offset=offset
        )
        variants = await repository.variants_by_product(s, [p.id for p in products])
    items = [ProductOut.build(p, variants[p.id], threshold) for p in products]
    return ProductPage(items=items, total=total, limit=limit, offset=offset)


async def get_product(db: Database, product_id: uuid.UUID) -> ProductOut:
    threshold = await stores_service.get_low_stock_threshold(db)
    async with db.store_transaction() as s:
        product = await repository.get_product(s, product_id)
        if product is None:
            raise ProductNotFound()
        variants = await repository.variants_by_product(s, [product_id])
    return ProductOut.build(product, variants[product_id], threshold)


async def list_categories(db: Database) -> list[str]:
    async with db.store_transaction() as s:
        return await repository.list_categories(s)


async def stock_history(
    db: Database, product_id: uuid.UUID, variant_id: uuid.UUID, *, limit: int = 50
) -> list[MovementOut]:
    async with db.store_transaction() as s:
        if await repository.get_variant(s, product_id, variant_id) is None:
            raise VariantNotFound()
        movements = await repository.list_movements(s, variant_id, limit=limit)
    return [MovementOut.build(m) for m in movements]


# --- Products ----------------------------------------------------------------------


async def create_product(
    db: Database, *, actor_user_id: uuid.UUID, data: ProductCreate
) -> ProductOut:
    """Creates a product with its variants. Starting stock is recorded as movements."""
    threshold = await stores_service.get_low_stock_threshold(db)
    with _database_rules():
        async with db.store_transaction() as s:
            product = await repository.add_product(s, **data.model_dump(exclude={"variants"}))
            variants = [
                await _add_variant(s, product.id, v, actor_user_id, position=i)
                for i, v in enumerate(data.variants)
            ]
            audit.record(
                s,
                action="product.created",
                entity_type="product",
                entity_id=product.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"name": product.name, "variants": [_snapshot(v) for v in variants]},
            )
    return ProductOut.build(product, variants, threshold)


async def update_product(
    db: Database, *, actor_user_id: uuid.UUID, product_id: uuid.UUID, update: ProductUpdate
) -> ProductOut:
    requested = update.changes()
    threshold = await stores_service.get_low_stock_threshold(db)
    async with db.store_transaction() as s:
        product = await repository.get_product(s, product_id, for_update=True)
        if product is None:
            raise ProductNotFound()
        changes = audit.describe_changes(
            {field: getattr(product, field) for field in requested}, requested
        )
        if changes:
            for field in changes:
                setattr(product, field, requested[field])
            await s.flush()
            await s.refresh(product)
            audit.record(
                s,
                action="product.updated",
                entity_type="product",
                entity_id=product.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"changes": changes},
            )
        variants = await repository.variants_by_product(s, [product_id])
    return ProductOut.build(product, variants[product_id], threshold)


async def delete_product(db: Database, *, actor_user_id: uuid.UUID, product_id: uuid.UUID) -> None:
    """Deletes a product that was never ordered, with its variants and stock history.
    Products in past orders must be deactivated instead, so old orders stay intact."""
    with _database_rules(**{_VARIANT_IN_ORDERS: ProductHasOrders}):
        async with db.store_transaction() as s:
            product = await repository.get_product(s, product_id, for_update=True)
            if product is None:
                raise ProductNotFound()
            variants = (await repository.variants_by_product(s, [product_id]))[product_id]
            audit.record(
                s,
                action="product.deleted",
                entity_type="product",
                entity_id=product_id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"name": product.name, "variants": [_snapshot(v) for v in variants]},
            )
            await repository.delete_product(s, product_id)


# --- Variants ----------------------------------------------------------------------


async def _add_variant(
    session: AsyncSession,
    product_id: uuid.UUID,
    data: VariantCreate,
    actor_user_id: uuid.UUID,
    *,
    position: int | None = None,
) -> ProductVariant:
    """Adds a variant after the existing ones, and records its starting stock."""
    if position is None:
        position = await repository.next_variant_position(session, product_id)
    variant = await repository.add_variant(
        session, product_id, position=position, **data.model_dump()
    )
    if variant.stock_quantity:
        await repository.add_movement(
            session,
            variant_id=variant.id,
            delta=variant.stock_quantity,
            reason=InventoryReason.INITIAL,
            actor_type=ActorType.OWNER,
            actor_user_id=actor_user_id,
        )
    return variant


async def _product_or_404(session: AsyncSession, product_id: uuid.UUID) -> Product:
    product = await repository.get_product(session, product_id)
    if product is None:
        raise ProductNotFound()
    return product


async def add_variant(
    db: Database, *, actor_user_id: uuid.UUID, product_id: uuid.UUID, data: VariantCreate
) -> VariantOut:
    threshold = await stores_service.get_low_stock_threshold(db)
    with _database_rules():
        async with db.store_transaction() as s:
            product = await _product_or_404(s, product_id)
            variant = await _add_variant(s, product_id, data, actor_user_id)
            audit.record(
                s,
                action="variant.created",
                entity_type="product_variant",
                entity_id=variant.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"product": product.name, **_snapshot(variant)},
            )
    return VariantOut.build(variant, product.base_price, threshold)


async def update_variant(
    db: Database,
    *,
    actor_user_id: uuid.UUID,
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    update: VariantUpdate,
) -> VariantOut:
    requested = update.changes()
    threshold = await stores_service.get_low_stock_threshold(db)
    with _database_rules():
        async with db.store_transaction() as s:
            product = await _product_or_404(s, product_id)
            variant = await repository.get_variant(s, product_id, variant_id, for_update=True)
            if variant is None:
                raise VariantNotFound()
            changes = audit.describe_changes(
                {field: getattr(variant, field) for field in requested}, requested
            )
            if changes:
                for field in changes:
                    setattr(variant, field, requested[field])
                await s.flush()
                await s.refresh(variant)
                audit.record(
                    s,
                    action="variant.updated",
                    entity_type="product_variant",
                    entity_id=variant.id,
                    actor_type=ActorType.OWNER,
                    actor_user_id=actor_user_id,
                    data={"product": product.name, "changes": changes},
                )
    return VariantOut.build(variant, product.base_price, threshold)


async def delete_variant(
    db: Database, *, actor_user_id: uuid.UUID, product_id: uuid.UUID, variant_id: uuid.UUID
) -> None:
    with _database_rules(**{_VARIANT_IN_ORDERS: VariantHasOrders}):
        async with db.store_transaction() as s:
            # Locking the product stops two requests from deleting its last two variants.
            product = await repository.get_product(s, product_id, for_update=True)
            if product is None:
                raise ProductNotFound()
            variant = await repository.get_variant(s, product_id, variant_id)
            if variant is None:
                raise VariantNotFound()
            if await repository.count_variants(s, product_id) <= 1:
                raise LastVariant()
            audit.record(
                s,
                action="variant.deleted",
                entity_type="product_variant",
                entity_id=variant_id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"product": product.name, **_snapshot(variant)},
            )
            await repository.delete_variant(s, variant_id)


# --- Stock -------------------------------------------------------------------------


async def change_stock(
    db: Database,
    *,
    actor_user_id: uuid.UUID,
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    change: StockChange,
) -> StockChangeOut:
    """Restocks or corrects a variant's stock and records the movement. The variant row is
    locked, so simultaneous changes are applied one after another and never lost."""
    threshold = await stores_service.get_low_stock_threshold(db)
    async with db.store_transaction() as s:
        product = await _product_or_404(s, product_id)
        variant = await repository.get_variant(s, product_id, variant_id, for_update=True)
        if variant is None:
            raise VariantNotFound()
        current = variant.stock_quantity
        new_total = change.set_to if change.set_to is not None else current + (change.delta or 0)
        if new_total < 0:
            raise InsufficientStock(
                f"Only {current} in stock, so {abs(change.delta or 0)} can't be removed."
            )
        movement = None
        if new_total != current:
            variant.stock_quantity = new_total
            movement = await repository.add_movement(
                s,
                variant_id=variant.id,
                delta=new_total - current,
                reason=change.movement_reason(),
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                note=change.note,
            )
            await s.refresh(variant)
    return StockChangeOut(
        variant=VariantOut.build(variant, product.base_price, threshold),
        movement=MovementOut.build(movement) if movement else None,
    )
