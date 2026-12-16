import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    ActorType,
    Base,
    CreatedAt,
    StoreScoped,
    UUIDPrimaryKey,
    check_in,
    tenant_table_args,
)


class AuditLog(UUIDPrimaryKey, StoreScoped, CreatedAt, Base):
    """Order changes, stock changes, handoffs and important store edits. Never updated."""

    __tablename__ = "audit_logs"

    actor_type: Mapped[str]
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Dotted name, e.g. "order.created", "order.cancelled", "handoff.requested".
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[uuid.UUID | None]
    # What changed, e.g. {"before": {...}, "after": {...}}.
    data: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")

    __table_args__ = tenant_table_args(
        Index(None, "store_id", "created_at"),
        Index(None, "entity_type", "entity_id"),
        check_in("actor_type", ActorType, name="actor_type_valid"),
    )
