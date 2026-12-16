import uuid

from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    Base,
    StoreScoped,
    Timestamps,
    UUIDPrimaryKey,
    same_store_fk,
    tenant_table_args,
)


class Customer(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """A customer of one store. The same person messaging two stores is two separate
    customers, so stores never see each other's customers (SRS 4.8)."""

    __tablename__ = "customers"

    # International format, digits only, as WhatsApp sends it: "201001234567".
    wa_phone: Mapped[str]
    name: Mapped[str | None]

    __table_args__ = tenant_table_args(
        UniqueConstraint("store_id", "wa_phone"),
        CheckConstraint("wa_phone ~ '^[0-9]{6,20}$'", name="wa_phone_digits"),
        referenced=True,
    )


class CustomerAddress(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    __tablename__ = "customer_addresses"

    customer_id: Mapped[uuid.UUID]
    label: Mapped[str | None]
    recipient_name: Mapped[str | None]
    phone: Mapped[str | None]
    city: Mapped[str]
    area: Mapped[str | None]
    address_line: Mapped[str]
    notes: Mapped[str | None]
    is_default: Mapped[bool] = mapped_column(default=False, server_default="false")

    __table_args__ = tenant_table_args(
        same_store_fk("customer_id", "customers", ondelete="CASCADE"),
        Index(
            "uq_customer_addresses_one_default",
            "customer_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )
