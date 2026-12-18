"""WhatsApp numbers, claim codes and message templates (SRS 6.2-6.5).

None of these tables is under RLS: a webhook has to find its store from `phone_number_id`
before any store is selected, and claiming a number reads a row that belongs to no store
yet. Only the channels module queries them. See docs/architecture/07-whatsapp.md.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base, CreatedAt, Timestamps, UUIDPrimaryKey, check_in


class ConnectionMethod(StrEnum):
    CLAIM_CODE = "claim_code"  # MVP: a number the platform team set up, claimed with a code
    EMBEDDED_SIGNUP = "embedded_signup"  # production: the owner's own number, through Meta


class ConnectionStatus(StrEnum):
    AVAILABLE = "available"  # set up by the operator, waiting to be claimed by a store
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"  # still the store's, but not working (token, Meta side)


class WhatsAppConnection(UUIDPrimaryKey, Timestamps, Base):
    """One WhatsApp Business number. The same table serves both onboarding methods, so
    adding Embedded Signup later needs no redesign (SRS 6.4)."""

    __tablename__ = "whatsapp_connections"

    # At most one number per store and one store per number. Empty while available.
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), unique=True
    )
    # International format, digits only, e.g. "201001234567". The owner types it to claim.
    phone_number: Mapped[str] = mapped_column(unique=True)
    # Meta's id for the number. Webhooks carry it, so it decides which store a message is
    # for, and sending uses it.
    phone_number_id: Mapped[str] = mapped_column(unique=True)
    # The WhatsApp Business account the number belongs to: the team's in the MVP, the
    # owner's own with Embedded Signup.
    waba_id: Mapped[str]
    meta_business_id: Mapped[str | None]
    # The approved display name shown to customers.
    display_name: Mapped[str | None]
    # Stored per connection, never as one global token, and encrypted with
    # TOKEN_ENCRYPTION_KEY. Never sent to the dashboard or the LLM.
    access_token_encrypted: Mapped[str]
    # Empty for tokens that don't expire, such as a system user's.
    token_expires_at: Mapped[datetime | None]
    connection_method: Mapped[str]
    status: Mapped[str] = mapped_column(
        default=ConnectionStatus.AVAILABLE, server_default="available"
    )
    connected_at: Mapped[datetime | None]
    disconnected_at: Mapped[datetime | None]

    __table_args__ = (
        check_in("connection_method", ConnectionMethod, name="connection_method_valid"),
        check_in("status", ConnectionStatus, name="status_valid"),
        CheckConstraint("phone_number ~ '^[0-9]{6,20}$'", name="phone_number_digits"),
        # Available numbers belong to no store; connected and disconnected ones do.
        CheckConstraint("(status = 'available') = (store_id IS NULL)", name="store_matches_status"),
        CheckConstraint(
            "status <> 'connected' OR connected_at IS NOT NULL", name="connected_at_set"
        ),
        # Only numbers the platform team set up wait to be claimed.
        CheckConstraint(
            "status <> 'available' OR connection_method = 'claim_code'",
            name="only_claim_code_numbers_wait",
        ),
    )


class ClaimCode(UUIDPrimaryKey, CreatedAt, Base):
    """A one-time code that lets one store claim one pre-provisioned number (SRS 6.2).

    Hashed, single use and expiring (SRS 7.2). Wrong guesses are counted so a code can be
    locked. Can be dropped once Embedded Signup replaces claim codes.
    """

    __tablename__ = "claim_codes"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("whatsapp_connections.id", ondelete="CASCADE"), index=True
    )
    # The code itself is shown to the operator once and never stored.
    code_hash: Mapped[str]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    failed_attempts: Mapped[int] = mapped_column(default=0, server_default="0")

    __table_args__ = (
        # At most one unused code per number: issuing a new one replaces the old one.
        Index(
            "uq_claim_codes_one_open_per_connection",
            "connection_id",
            unique=True,
            postgresql_where=text("used_at IS NULL"),
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("failed_attempts >= 0", name="failed_attempts_non_negative"),
    )


class TemplatePurpose(StrEnum):
    """Which order update a template carries outside the 24-hour window (SRS 6.5)."""

    ORDER_CONFIRMED = "order_confirmed"
    ORDER_SHIPPED = "order_shipped"
    ORDER_DELIVERED = "order_delivered"
    ORDER_CANCELLED = "order_cancelled"
    ORDER_REJECTED = "order_rejected"


class TemplateCategory(StrEnum):
    UTILITY = "utility"  # the MVP sends no marketing messages


class TemplateStatus(StrEnum):
    """Meta's review status. Only approved templates are sent."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PAUSED = "paused"
    DISABLED = "disabled"


class WhatsAppTemplate(UUIDPrimaryKey, Timestamps, Base):
    """A message template and its approval status in one WhatsApp Business account.

    Meta approves templates per business account, not per number, so rows are keyed by
    `waba_id`. In the MVP every number shares the team's account and one set covers all.
    """

    __tablename__ = "whatsapp_templates"

    waba_id: Mapped[str]
    purpose: Mapped[str]
    # The template's name and language in Meta, e.g. "order_shipped_v1" and "ar".
    name: Mapped[str]
    language: Mapped[str]
    category: Mapped[str] = mapped_column(
        default=TemplateCategory.UTILITY, server_default="utility"
    )
    # The text with numbered placeholders, e.g. "تم شحن طلبك رقم {{1}} ...".
    body: Mapped[str]
    status: Mapped[str] = mapped_column(default=TemplateStatus.PENDING, server_default="pending")
    meta_template_id: Mapped[str | None]
    rejection_reason: Mapped[str | None]
    # When the status was last read from Meta.
    synced_at: Mapped[datetime | None]

    __table_args__ = (
        UniqueConstraint("waba_id", "name", "language"),
        UniqueConstraint("waba_id", "purpose", "language"),
        check_in("purpose", TemplatePurpose, name="purpose_valid"),
        check_in("category", TemplateCategory, name="category_valid"),
        check_in("status", TemplateStatus, name="status_valid"),
    )
