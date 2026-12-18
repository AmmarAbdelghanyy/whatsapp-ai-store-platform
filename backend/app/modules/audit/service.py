"""Audit trail of important operations (SRS 7.6)."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.orm import ActorType
from app.core.tenancy import current_store_id
from app.modules.audit.models import AuditLog


def record(
    session: AsyncSession,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Adds an audit entry for the current store to the caller's transaction, so it is
    saved only if the operation itself is saved."""
    session.add(
        AuditLog(
            store_id=current_store_id(),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            data=data or {},
        )
    )
