"""Queries on stores and subscriptions. These tables are read while working out which
store a request belongs to, so they are not under row-level security."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.stores.models import Store, Subscription


async def find_store_id_by_owner(session: AsyncSession, owner_id: uuid.UUID) -> uuid.UUID | None:
    return await session.scalar(select(Store.id).where(Store.owner_id == owner_id))


async def get_store(
    session: AsyncSession, store_id: uuid.UUID, *, for_update: bool = False
) -> Store | None:
    """for_update=True locks the row until the transaction ends, so changes to one store
    happen one at a time."""
    return await session.get(Store, store_id, with_for_update=for_update)


async def add_store(session: AsyncSession, *, owner_id: uuid.UUID, **fields: Any) -> Store:
    store = Store(owner_id=owner_id, **fields)
    session.add(store)
    await session.flush()
    await session.refresh(store)  # load server defaults such as created_at
    return store


async def add_subscription(
    session: AsyncSession,
    *,
    store_id: uuid.UUID,
    plan: str,
    starts_at: datetime,
    ends_at: datetime,
    notes: str | None = None,
) -> Subscription:
    subscription = Subscription(
        store_id=store_id, plan=plan, starts_at=starts_at, ends_at=ends_at, notes=notes
    )
    session.add(subscription)
    await session.flush()
    return subscription


async def list_subscriptions(session: AsyncSession, store_id: uuid.UUID) -> Sequence[Subscription]:
    return (
        await session.scalars(select(Subscription).where(Subscription.store_id == store_id))
    ).all()
