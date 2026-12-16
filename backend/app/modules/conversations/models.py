import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    Base,
    CreatedAt,
    StoreScoped,
    Timestamps,
    UUIDPrimaryKey,
    check_in,
    same_store_fk,
    tenant_table_args,
)


class Channel(StrEnum):
    WHATSAPP = "whatsapp"
    PLAYGROUND = "playground"


class ConversationMode(StrEnum):
    AGENT = "agent"  # the AI answers
    HUMAN = "human"  # handed off: the AI stays silent until the owner returns control


class Conversation(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """One continuous chat between a customer and a store on one channel."""

    __tablename__ = "conversations"

    customer_id: Mapped[uuid.UUID]
    channel: Mapped[str]
    mode: Mapped[str] = mapped_column(default=ConversationMode.AGENT, server_default="agent")
    last_message_at: Mapped[datetime | None]
    # Starts WhatsApp's 24-hour window for free-form replies.
    last_customer_message_at: Mapped[datetime | None]

    __table_args__ = tenant_table_args(
        same_store_fk("customer_id", "customers", ondelete="CASCADE"),
        UniqueConstraint("store_id", "customer_id", "channel"),
        Index(None, "store_id", "last_message_at"),
        check_in("channel", Channel, name="channel_valid"),
        check_in("mode", ConversationMode, name="mode_valid"),
        referenced=True,
    )


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class SenderType(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    OWNER = "owner"
    SYSTEM = "system"


class MessageType(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"
    STICKER = "sticker"
    LOCATION = "location"
    INTERACTIVE = "interactive"
    TEMPLATE = "template"
    UNSUPPORTED = "unsupported"


class DeliveryStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class Message(UUIDPrimaryKey, StoreScoped, CreatedAt, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID]
    direction: Mapped[str]
    sender_type: Mapped[str]
    message_type: Mapped[str] = mapped_column(default=MessageType.TEXT, server_default="text")
    body: Mapped[str | None]
    # Channel-specific extras: media ids, template name, raw fields we may need later.
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    # WhatsApp's message id. Unique per store, so a re-delivered webhook is ignored.
    channel_message_id: Mapped[str | None]
    # Outbound messages only.
    delivery_status: Mapped[str | None]
    # Set when the owner wrote the message from the dashboard.
    sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = tenant_table_args(
        same_store_fk("conversation_id", "conversations", ondelete="CASCADE"),
        UniqueConstraint("store_id", "channel_message_id"),
        Index(None, "conversation_id", "created_at"),
        check_in("direction", MessageDirection, name="direction_valid"),
        check_in("sender_type", SenderType, name="sender_type_valid"),
        check_in("message_type", MessageType, name="message_type_valid"),
        check_in("delivery_status", DeliveryStatus, name="delivery_status_valid"),
    )


class HandoffReason(StrEnum):
    CUSTOMER_REQUEST = "customer_request"
    AGENT_UNRESOLVED = "agent_unresolved"  # clarification attempts used up
    NEEDS_HUMAN = "needs_human"  # returns, complaints, anything no tool covers
    GUARDRAIL = "guardrail"  # replies rejected by the output guardrail
    OWNER_TAKEOVER = "owner_takeover"


class HandoffStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class Handoff(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    __tablename__ = "handoffs"

    conversation_id: Mapped[uuid.UUID]
    reason: Mapped[str]
    detail: Mapped[str | None]
    status: Mapped[str] = mapped_column(default=HandoffStatus.OPEN, server_default="open")
    resolved_at: Mapped[datetime | None]
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = tenant_table_args(
        same_store_fk("conversation_id", "conversations", ondelete="CASCADE"),
        # At most one open handoff per conversation.
        Index(
            "uq_handoffs_one_open_per_conversation",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        check_in("reason", HandoffReason, name="reason_valid"),
        check_in("status", HandoffStatus, name="status_valid"),
    )
