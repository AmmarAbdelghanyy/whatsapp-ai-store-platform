import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.governorates import Governorate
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
    """The order lifecycle from SRS 4.6.1."""

    NEW = "new"  # created after the customer confirmed; waiting for the owner
    CONFIRMED = "confirmed"  # the owner accepted it and is preparing it
    SHIPPED = "shipped"  # handed to delivery
    DELIVERED = "delivered"  # received and paid (cash on delivery)
    CANCELLED = "cancelled"  # by the customer while NEW, or by the owner before shipping
    REJECTED = "rejected"  # the owner refused it while NEW


# Every allowed status change. DELIVERED, CANCELLED and REJECTED are final.
ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.NEW: frozenset(
        {OrderStatus.CONFIRMED, OrderStatus.CANCELLED, OrderStatus.REJECTED}
    ),
    OrderStatus.CONFIRMED: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELLED}),
    OrderStatus.SHIPPED: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
}

# Customers may change or cancel an order only while it is NEW. After that their
# requests go to a human (SRS 4.6.1).
CUSTOMER_MODIFIABLE_STATUSES = frozenset({OrderStatus.NEW})
CUSTOMER_CANCELLABLE_STATUSES = frozenset({OrderStatus.NEW})

# Moving to these statuses puts the order's items back in stock (SRS 4.6.3).
STOCK_RESTORING_STATUSES = frozenset({OrderStatus.CANCELLED, OrderStatus.REJECTED})


class CancelledBy(StrEnum):
    CUSTOMER = "customer"
    OWNER = "owner"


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
    status: Mapped[str] = mapped_column(default=OrderStatus.NEW, server_default="new")
    payment_method: Mapped[str] = mapped_column(
        default=PaymentMethod.CASH_ON_DELIVERY, server_default="cod"
    )
    source: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    # Computed by the backend, never by the LLM (SRS 4.6.2).
    subtotal: Mapped[Decimal]
    # From the store's shipping zone for the governorate at order time (SRS 4.6.5).
    shipping_fee: Mapped[Decimal] = mapped_column(default=Decimal("0"), server_default="0")
    total: Mapped[Decimal]
    delivery_governorate: Mapped[str]
    # Recipient name, phone and address, copied at order time so later address edits
    # don't change old orders.
    delivery_address: Mapped[dict[str, Any]]
    notes: Mapped[str | None]
    # The conversation the agent created it from, if any.
    conversation_id: Mapped[uuid.UUID | None]
    # The pending action id for agent orders, so confirming twice can't create two orders.
    idempotency_key: Mapped[str | None]
    # When each status was reached. Check constraints keep them in line with `status`.
    confirmed_at: Mapped[datetime | None]
    shipped_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
    rejected_at: Mapped[datetime | None]
    cancelled_by: Mapped[str | None]
    # Why it was cancelled or rejected.
    status_reason: Mapped[str | None]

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
        check_in("delivery_governorate", Governorate, name="delivery_governorate_valid"),
        check_in("cancelled_by", CancelledBy, name="cancelled_by_valid"),
        CheckConstraint("order_number > 0", name="order_number_positive"),
        CheckConstraint("subtotal >= 0 AND shipping_fee >= 0", name="amounts_non_negative"),
        CheckConstraint("total = subtotal + shipping_fee", name="total_matches"),
        # The lifecycle, as far as the database can see it (SRS 4.6.1).
        CheckConstraint(
            "(status NOT IN ('confirmed', 'shipped', 'delivered') OR confirmed_at IS NOT NULL)"
            " AND (status NOT IN ('new', 'rejected') OR confirmed_at IS NULL)",
            name="confirmed_at_matches_status",
        ),
        CheckConstraint(
            "(status IN ('shipped', 'delivered')) = (shipped_at IS NOT NULL)",
            name="shipped_at_matches_status",
        ),
        CheckConstraint(
            "(status = 'delivered') = (delivered_at IS NOT NULL)",
            name="delivered_at_matches_status",
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)"
            " AND (status = 'cancelled') = (cancelled_by IS NOT NULL)",
            name="cancelled_matches_status",
        ),
        CheckConstraint(
            "(status = 'rejected') = (rejected_at IS NOT NULL)",
            name="rejected_at_matches_status",
        ),
        # Customers can only cancel orders the owner hasn't confirmed yet.
        CheckConstraint(
            "cancelled_by IS DISTINCT FROM 'customer' OR confirmed_at IS NULL",
            name="customer_cancels_only_new",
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
