"""Queries on products, variants and stock history.

Every function runs inside a store transaction, so row-level security limits it to the
current store. New rows take their store id from the current store context.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import current_store_id
from app.modules.catalog.models import InventoryMovement, Product, ProductVariant


def _contains(value: str) -> str:
    """ILIKE pattern that matches `value` literally, even if it contains % or _."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_products(
    session: AsyncSession,
    *,
    search: str | None,
    category: str | None,
    is_active: bool | None,
    limit: int,
    offset: int,
) -> tuple[Sequence[Product], int]:
    query: Select[tuple[Product]] = select(Product)
    if search:
        pattern = _contains(search)
        skus = select(ProductVariant.product_id).where(
            ProductVariant.sku.ilike(pattern, escape="\\")
        )
        query = query.where(
            or_(
                Product.name.ilike(pattern, escape="\\"),
                Product.description.ilike(pattern, escape="\\"),
                Product.category.ilike(pattern, escape="\\"),
                Product.id.in_(skus),
            )
        )
    if category:
        query = query.where(func.lower(Product.category) == category.lower())
    if is_active is not None:
        query = query.where(Product.is_active.is_(is_active))

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    page = await session.scalars(
        query.order_by(Product.created_at.desc(), Product.id).limit(limit).offset(offset)
    )
    return page.all(), total or 0


async def variants_by_product(
    session: AsyncSession, product_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ProductVariant]]:
    grouped: dict[uuid.UUID, list[ProductVariant]] = defaultdict(list)
    if not product_ids:
        return grouped
    variants = await session.scalars(
        select(ProductVariant)
        .where(ProductVariant.product_id.in_(product_ids))
        .order_by(ProductVariant.position, ProductVariant.created_at, ProductVariant.id)
    )
    for variant in variants:
        grouped[variant.product_id].append(variant)
    return grouped


async def list_categories(session: AsyncSession) -> list[str]:
    rows = await session.scalars(
        select(Product.category)
        .where(Product.category.is_not(None))
        .group_by(Product.category)
        .order_by(func.lower(Product.category))
    )
    return list(rows)


async def get_product(
    session: AsyncSession, product_id: uuid.UUID, *, for_update: bool = False
) -> Product | None:
    return await session.get(Product, product_id, with_for_update=for_update)


async def add_product(session: AsyncSession, **fields: Any) -> Product:
    product = Product(store_id=current_store_id(), **fields)
    session.add(product)
    await session.flush()
    await session.refresh(product)
    return product


async def get_variant(
    session: AsyncSession,
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> ProductVariant | None:
    query = select(ProductVariant).where(
        ProductVariant.id == variant_id, ProductVariant.product_id == product_id
    )
    if for_update:
        query = query.with_for_update()
    return await session.scalar(query)


async def add_variant(
    session: AsyncSession, product_id: uuid.UUID, **fields: Any
) -> ProductVariant:
    variant = ProductVariant(store_id=current_store_id(), product_id=product_id, **fields)
    session.add(variant)
    await session.flush()
    await session.refresh(variant)
    return variant


async def next_variant_position(session: AsyncSession, product_id: uuid.UUID) -> int:
    last = await session.scalar(
        select(func.max(ProductVariant.position)).where(ProductVariant.product_id == product_id)
    )
    return 0 if last is None else last + 1


async def count_variants(session: AsyncSession, product_id: uuid.UUID) -> int:
    count = await session.scalar(
        select(func.count()).where(ProductVariant.product_id == product_id)
    )
    return count or 0


async def add_movement(
    session: AsyncSession,
    *,
    variant_id: uuid.UUID,
    delta: int,
    reason: str,
    actor_type: str,
    actor_user_id: uuid.UUID | None,
    note: str | None = None,
    order_id: uuid.UUID | None = None,
) -> InventoryMovement:
    movement = InventoryMovement(
        store_id=current_store_id(),
        variant_id=variant_id,
        delta=delta,
        reason=reason,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        note=note,
        order_id=order_id,
    )
    session.add(movement)
    await session.flush()
    await session.refresh(movement)
    return movement


async def list_movements(
    session: AsyncSession, variant_id: uuid.UUID, *, limit: int
) -> Sequence[InventoryMovement]:
    rows = await session.scalars(
        select(InventoryMovement)
        .where(InventoryMovement.variant_id == variant_id)
        .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
        .limit(limit)
    )
    return rows.all()


async def delete_product(session: AsyncSession, product_id: uuid.UUID) -> None:
    """Deletes the product, its variants and their stock history. The database refuses if
    any variant appears in an order."""
    variant_ids = select(ProductVariant.id).where(ProductVariant.product_id == product_id)
    await session.execute(
        delete(InventoryMovement).where(InventoryMovement.variant_id.in_(variant_ids))
    )
    await session.execute(delete(Product).where(Product.id == product_id))
    await session.flush()


async def delete_variant(session: AsyncSession, variant_id: uuid.UUID) -> None:
    await session.execute(
        delete(InventoryMovement).where(InventoryMovement.variant_id == variant_id)
    )
    await session.execute(delete(ProductVariant).where(ProductVariant.id == variant_id))
    await session.flush()
