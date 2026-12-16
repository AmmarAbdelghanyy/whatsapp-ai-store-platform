import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base, Timestamps, UUIDPrimaryKey, check_in


class Store(UUIDPrimaryKey, Timestamps, Base):
    """The tenant. Not under RLS itself: it is looked up while working out which store a
    request belongs to. Only the identity, stores and channels modules query it."""

    __tablename__ = "stores"

    # One store per owner in the MVP (SRS 3.1). Drop the unique flag to allow several.
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True
    )
    name: Mapped[str]
    business_type: Mapped[str] = mapped_column(default="clothing", server_default="clothing")
    description: Mapped[str | None]
    contact_phone: Mapped[str | None]
    contact_email: Mapped[str | None]
    address: Mapped[str | None]
    currency: Mapped[str] = mapped_column(String(3))
    timezone: Mapped[str] = mapped_column(default="UTC", server_default="UTC")
    # Example: {"mon": [["10:00", "22:00"]], "fri": []}
    working_hours: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    agent_enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Flat delivery fee added to every order until a zone-based model is decided.
    shipping_fee: Mapped[Decimal] = mapped_column(default=Decimal("0"), server_default="0")
    low_stock_threshold: Mapped[int] = mapped_column(default=3, server_default="3")
    # Last per-store order number handed out; incremented under a row lock.
    last_order_number: Mapped[int] = mapped_column(default=0, server_default="0")

    __table_args__ = (
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso_code"),
        CheckConstraint("shipping_fee >= 0", name="shipping_fee_non_negative"),
        CheckConstraint("low_stock_threshold >= 0", name="low_stock_threshold_non_negative"),
        CheckConstraint("last_order_number >= 0", name="last_order_number_non_negative"),
    )


class SubscriptionPlan(StrEnum):
    TRIAL = "trial"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class Subscription(UUIDPrimaryKey, Timestamps, Base):
    """One paid (or trial) period. The latest period decides whether the agent may run.
    Not under RLS: the subscription check runs before store data is loaded."""

    __tablename__ = "subscriptions"

    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True
    )
    plan: Mapped[str]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    notes: Mapped[str | None]

    __table_args__ = (
        check_in("plan", SubscriptionPlan, name="plan_valid"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
    )
