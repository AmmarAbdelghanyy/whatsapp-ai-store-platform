import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    Base,
    StoreScoped,
    Timestamps,
    UUIDPrimaryKey,
    check_in,
    same_store_fk,
    tenant_table_args,
)


class OrderStatus(StrEnum):
    PLACED = "placed"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


# Proposed default until the team decides (see docs/architecture, open questions).
CUSTOMER_MODIFIABLE_STATUSES = frozenset({OrderStatus.PLACED})
CUSTOMER_CANCELLABLE_STATUSES = frozenset({OrderStatus.PLACED, OrderStatus.PROCESSING})


class PaymentMethod(StrEnum):
    CASH_ON_DELIVERY = "cod"


class OrderSource(StrEnum):
    AGENT = "agent"
    OWNER = "owner"


class Order(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    __tablename__ = "orders"

    customer_id: Mapped[uuid.UUID]
    # Human-friendly number, counted per store: 1, 2, 3...
    order_number: Mapped[int]
    status: Mapped[str] = mapped_column(default=OrderStatus.PLACED, server_default="placed")
    payment_method: Mapped[str] = mapped_column(
        default=PaymentMethod.CASH_ON_DELIVERY, server_default="cod"
    )
    source: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    subtotal: Mapped[Decimal]
    shipping_fee: Mapped[Decimal] = mapped_column(default=Decimal("0"), server_default="0")
    total: Mapped[Decimal]
    # Copied at order time, so later address edits don't change old orders.
    delivery_address: Mapped[dict[str, Any]]
    notes: Mapped[str | None]
    # The conversation the agent created it from, if any.
    conversation_id: Mapped[uuid.UUID | None]
    # The pending action id for agent orders, so confirming twice can't create two orders.
    idempotency_key: Mapped[str | None]
    cancelled_at: Mapped[datetime | None]
    cancel_reason: Mapped[str | None]

    __table_args__ = tenant_table_args(
        same_store_fk("customer_id", "customers"),
        same_store_fk("conversation_id", "conversations", ondelete="SET NULL (conversation_id)"),
        UniqueConstraint("store_id", "order_number"),
        UniqueConstraint("store_id", "idempotency_key"),
        Index(None, "store_id", "status", "created_at"),
        Index(None, "customer_id"),
        check_in("status", OrderStatus, name="status_valid"),
        check_in("payment_method", PaymentMethod, name="payment_method_valid"),
        check_in("source", OrderSource, name="source_valid"),
        CheckConstraint("order_number > 0", name="order_number_positive"),
        CheckConstraint("subtotal >= 0 AND shipping_fee >= 0", name="amounts_non_negative"),
        CheckConstraint("total = subtotal + shipping_fee", name="total_matches"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name="cancelled_at_matches_status",
        ),
        referenced=True,
    )


class OrderItem(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    __tablename__ = "order_items"

    order_id: Mapped[uuid.UUID]
    variant_id: Mapped[uuid.UUID]
    # Copied at order time, so later product edits don't change old orders.
    product_name: Mapped[str]
    variant_options: Mapped[dict[str, Any]]
    unit_price: Mapped[Decimal]
    quantity: Mapped[int]
    line_total: Mapped[Decimal]

    __table_args__ = tenant_table_args(
        same_store_fk("order_id", "orders", ondelete="CASCADE"),
        same_store_fk("variant_id", "product_variants"),
        UniqueConstraint("order_id", "variant_id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("line_total = unit_price * quantity", name="line_total_matches"),
    )
