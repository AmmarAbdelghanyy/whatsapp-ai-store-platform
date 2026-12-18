"""Audit trail of important operations (SRS 7.6)."""

import uuid
from collections.abc import Mapping
from typing import Any

from pydantic_core import to_jsonable_python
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


def describe_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """{"field": {"from": old, "to": new}} for each field in `after` whose value changed,
    with values converted to JSON (decimals and ids become strings)."""
    changes = {}
    for field, new in after.items():
        old = before.get(field)
        old_json, new_json = to_jsonable_python(old), to_jsonable_python(new)
        # Equal values can look different: Decimal("5.5") vs "5.50", a tuple vs a list.
        if old != new and old_json != new_json:
            changes[field] = {"from": old_json, "to": new_json}
    return changes
