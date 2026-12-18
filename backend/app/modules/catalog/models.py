import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    ActorType,
    Base,
    CreatedAt,
    StoreScoped,
    Timestamps,
    UUIDPrimaryKey,
    check_in,
    same_store_fk,
    tenant_table_args,
)


class Product(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    __tablename__ = "products"

    name: Mapped[str]
    description: Mapped[str | None]
    category: Mapped[str | None]
    # Extra facts the agent can mention, e.g. {"material": "cotton", "fit": "oversized"}.
    attributes: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    base_price: Mapped[Decimal]
    # Products that appear in orders are deactivated instead of deleted.
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")

    __table_args__ = tenant_table_args(
        CheckConstraint("base_price >= 0", name="base_price_non_negative"),
        referenced=True,
    )


class ProductVariant(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """One sellable combination of options, such as size M in black. Stock lives here."""

    __tablename__ = "product_variants"

    product_id: Mapped[uuid.UUID]
    sku: Mapped[str | None]
    # Generic so other kinds of business can use other options: {"size": "M", "color": "black"}
    options: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    # Empty means the product's base price.
    price: Mapped[Decimal | None]
    stock_quantity: Mapped[int] = mapped_column(default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    # Display order within the product: sizes are listed as the owner added them
    # (S, M, L, XL), not alphabetically.
    position: Mapped[int] = mapped_column(default=0, server_default="0")

    __table_args__ = tenant_table_args(
        same_store_fk("product_id", "products", ondelete="CASCADE"),
        UniqueConstraint("product_id", "options"),
        Index(
            "uq_product_variants_store_id_sku",
            "store_id",
            "sku",
            unique=True,
            postgresql_where=text("sku IS NOT NULL"),
        ),
        CheckConstraint("jsonb_typeof(options) = 'object'", name="options_is_object"),
        CheckConstraint("price IS NULL OR price >= 0", name="price_non_negative"),
        CheckConstraint("stock_quantity >= 0", name="stock_non_negative"),
        CheckConstraint("position >= 0", name="position_non_negative"),
        referenced=True,
    )


class InventoryReason(StrEnum):
    INITIAL = "initial"
    RESTOCK = "restock"
    ADJUSTMENT = "adjustment"
    # Orders reduce stock when they are created and give it back when they are
    # cancelled or rejected (SRS 4.6.3).
    ORDER_PLACED = "order_placed"
    ORDER_MODIFIED = "order_modified"
    ORDER_CANCELLED = "order_cancelled"
    ORDER_REJECTED = "order_rejected"


class InventoryMovement(UUIDPrimaryKey, StoreScoped, CreatedAt, Base):
    """Every stock change, written in the same transaction as the change (SRS 7.6).
    Rows are never updated."""

    __tablename__ = "inventory_movements"

    variant_id: Mapped[uuid.UUID]
    order_id: Mapped[uuid.UUID | None]
    delta: Mapped[int]
    reason: Mapped[str]
    actor_type: Mapped[str]
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None]

    __table_args__ = tenant_table_args(
        same_store_fk("variant_id", "product_variants"),
        same_store_fk("order_id", "orders"),
        Index(None, "variant_id", "created_at"),
        CheckConstraint("delta <> 0", name="delta_not_zero"),
        check_in("reason", InventoryReason, name="reason_valid"),
        check_in("actor_type", ActorType, name="actor_type_valid"),
    )
