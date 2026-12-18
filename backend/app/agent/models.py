import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Index, text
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


class PendingActionType(StrEnum):
    CREATE_ORDER = "create_order"
    MODIFY_ORDER = "modify_order"
    CANCEL_ORDER = "cancel_order"


class PendingActionStatus(StrEnum):
    PENDING = "pending"  # summary shown, waiting for the customer's answer
    CONFIRMED = "confirmed"  # customer said yes and the backend executed it
    REJECTED = "rejected"  # customer said no
    SUPERSEDED = "superseded"  # replaced by a newer proposal
    EXPIRED = "expired"


class PendingAction(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """An order change the agent proposed and the customer has not confirmed yet.

    The LLM can only create these. Backend code executes one after an explicit
    confirmation, re-checking stock and prices (see docs/architecture/03-ai-agent.md).
    """

    __tablename__ = "pending_actions"

    conversation_id: Mapped[uuid.UUID]
    action_type: Mapped[str]
    # The order to change or cancel. Empty for new orders.
    order_id: Mapped[uuid.UUID | None]
    # Exactly what will be executed, as validated by the backend.
    payload: Mapped[dict[str, Any]]
    # The text the customer saw and confirmed.
    summary: Mapped[str]
    status: Mapped[str] = mapped_column(
        default=PendingActionStatus.PENDING, server_default="pending"
    )
    expires_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]

    __table_args__ = tenant_table_args(
        same_store_fk("conversation_id", "conversations", ondelete="CASCADE"),
        same_store_fk("order_id", "orders", ondelete="CASCADE"),
        # At most one proposal waiting for an answer per conversation.
        Index(
            "uq_pending_actions_one_pending_per_conversation",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        check_in("action_type", PendingActionType, name="action_type_valid"),
        check_in("status", PendingActionStatus, name="status_valid"),
    )
