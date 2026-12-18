"""Products, variants and stock: /api/v1/products/...

Every endpoint here runs for the logged-in owner's store: the router-level dependency
sets the store context, so no endpoint can forget it.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUserDep, DbDep, get_current_store
from app.modules.catalog import service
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

router = APIRouter(prefix="/products", tags=["products"], dependencies=[Depends(get_current_store)])

VARIANT = "/{product_id}/variants/{variant_id}"


@router.get("")
async def list_products(
    db: DbDep,
    q: Annotated[
        str | None, Query(max_length=100, description="Search name, description, category, SKU")
    ] = None,
    category: Annotated[str | None, Query(max_length=60)] = None,
    is_active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProductPage:
    """The store's products, newest first, with their variants."""
    return await service.list_products(
        db,
        search=q.strip() if q else None,
        category=category,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )


@router.get("/categories")
async def list_categories(db: DbDep) -> list[str]:
    """Categories already used in this store, for the dashboard's category picker."""
    return await service.list_categories(db)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(body: ProductCreate, user: CurrentUserDep, db: DbDep) -> ProductOut:
    """Creates a product with at least one variant (e.g. one per size and colour)."""
    return await service.create_product(db, actor_user_id=user.id, data=body)


@router.get("/{product_id}")
async def get_product(product_id: uuid.UUID, db: DbDep) -> ProductOut:
    return await service.get_product(db, product_id)


@router.patch("/{product_id}")
async def update_product(
    product_id: uuid.UUID, body: ProductUpdate, user: CurrentUserDep, db: DbDep
) -> ProductOut:
    """Changes product details. Set `is_active` to false to hide it from customers."""
    return await service.update_product(
        db, actor_user_id=user.id, product_id=product_id, update=body
    )


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(product_id: uuid.UUID, user: CurrentUserDep, db: DbDep) -> None:
    """Deletes a product that was never ordered. Ordered products answer 409
    `product_has_orders`: deactivate them instead."""
    await service.delete_product(db, actor_user_id=user.id, product_id=product_id)


@router.post("/{product_id}/variants", status_code=status.HTTP_201_CREATED)
async def add_variant(
    product_id: uuid.UUID, body: VariantCreate, user: CurrentUserDep, db: DbDep
) -> VariantOut:
    return await service.add_variant(db, actor_user_id=user.id, product_id=product_id, data=body)


@router.patch(VARIANT)
async def update_variant(
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    body: VariantUpdate,
    user: CurrentUserDep,
    db: DbDep,
) -> VariantOut:
    """Changes a variant's SKU, options, price or active flag. Use the stock endpoint for
    stock."""
    return await service.update_variant(
        db, actor_user_id=user.id, product_id=product_id, variant_id=variant_id, update=body
    )


@router.delete(VARIANT, status_code=status.HTTP_204_NO_CONTENT)
async def delete_variant(
    product_id: uuid.UUID, variant_id: uuid.UUID, user: CurrentUserDep, db: DbDep
) -> None:
    await service.delete_variant(
        db, actor_user_id=user.id, product_id=product_id, variant_id=variant_id
    )


@router.post(f"{VARIANT}/stock")
async def change_stock(
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    body: StockChange,
    user: CurrentUserDep,
    db: DbDep,
) -> StockChangeOut:
    """Adds or removes stock (`delta`), or sets the counted total (`set_to`). Every change
    is kept in the variant's stock history."""
    return await service.change_stock(
        db, actor_user_id=user.id, product_id=product_id, variant_id=variant_id, change=body
    )


@router.get(f"{VARIANT}/stock-history")
async def stock_history(
    product_id: uuid.UUID,
    variant_id: uuid.UUID,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MovementOut]:
    """Stock changes for one variant, newest first."""
    return await service.stock_history(db, product_id, variant_id, limit=limit)
