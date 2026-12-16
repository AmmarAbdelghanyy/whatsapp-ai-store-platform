from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base, CreatedAt, StoreScoped, UUIDPrimaryKey, check_in, tenant_table_args


class NotificationType(StrEnum):
    """The events from SRS 4.10."""

    NEW_ORDER = "new_order"
    HANDOFF = "handoff"
    LOW_STOCK = "low_stock"
    SUBSCRIPTION_EXPIRING = "subscription_expiring"
    SUBSCRIPTION_EXPIRED = "subscription_expired"


class Notification(UUIDPrimaryKey, StoreScoped, CreatedAt, Base):
    __tablename__ = "notifications"

    type: Mapped[str]
    title: Mapped[str]
    body: Mapped[str | None]
    data: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    # Stops the same alert being raised twice, e.g. "low_stock:<variant id>".
    dedupe_key: Mapped[str | None]
    read_at: Mapped[datetime | None]
    emailed_at: Mapped[datetime | None]

    __table_args__ = tenant_table_args(
        UniqueConstraint("store_id", "dedupe_key"),
        Index(None, "store_id", "created_at"),
        check_in("type", NotificationType, name="type_valid"),
    )
