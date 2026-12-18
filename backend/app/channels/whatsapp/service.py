"""WhatsApp numbers linked to stores (SRS 4.1, 6.2).

For now this only answers whether the current store's number is connected. Claim codes,
webhooks and sending come with the WhatsApp milestone (docs/architecture/07-whatsapp.md).
"""

from sqlalchemy import exists, select

from app.channels.whatsapp.models import ConnectionStatus, WhatsAppConnection
from app.core.db import Database
from app.core.tenancy import current_store_id


async def has_connected_number(db: Database) -> bool:
    """Whether the current store has a WhatsApp number that is connected. The AI agent can
    be switched on only then (SRS 4.1)."""
    query = select(
        exists().where(
            WhatsAppConnection.store_id == current_store_id(),
            WhatsAppConnection.status == ConnectionStatus.CONNECTED,
        )
    )
    # Not under row-level security: webhooks read this table before a store is known.
    async with db.system_transaction() as s:
        return bool(await s.scalar(query))
