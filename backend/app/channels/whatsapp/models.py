import uuid
from enum import StrEnum

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import Base, Timestamps, UUIDPrimaryKey, check_in


class WhatsAppAccountStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    DISABLED = "disabled"


class WhatsAppAccount(UUIDPrimaryKey, Timestamps, Base):
    """A store's connected WhatsApp Business number.

    Not under RLS: an incoming webhook is matched to its store through `phone_number_id`
    before any store is known. Only the channels module queries this table.
    """

    __tablename__ = "whatsapp_accounts"

    # One number per store in the MVP.
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), unique=True
    )
    # Meta's id for the number. Webhooks carry it, so it decides which store a message is for.
    phone_number_id: Mapped[str] = mapped_column(unique=True)
    waba_id: Mapped[str | None]
    display_phone_number: Mapped[str | None]
    # Encrypted with TOKEN_ENCRYPTION_KEY. Empty while using Meta's test number.
    access_token_encrypted: Mapped[str | None]
    status: Mapped[str] = mapped_column(
        default=WhatsAppAccountStatus.PENDING, server_default="pending"
    )

    __table_args__ = (check_in("status", WhatsAppAccountStatus, name="status_valid"),)
