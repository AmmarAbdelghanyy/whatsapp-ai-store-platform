"""Store creation and the current store's profile and subscription (SRS 4.1, 4.11)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.db import Database, scope_to_current_store, violated_constraint
from app.core.errors import ConflictError, NotFoundError
from app.core.orm import ActorType
from app.core.tenancy import current_store_id, store_context
from app.modules.audit import service as audit
from app.modules.stores import repository
from app.modules.stores.models import Store, SubscriptionPlan
from app.modules.stores.schemas import StoreCreate, StoreUpdate
from app.modules.stores.subscriptions import SubscriptionStatus, subscription_status


class StoreAlreadyExists(ConflictError):
    code = "store_exists"
    message = "You already have a store. Each account has one store."


class StoreNotFound(NotFoundError):
    code = "store_not_found"
    message = "Store not found."


def _grace() -> timedelta:
    return timedelta(days=get_settings().subscription_grace_days)


async def find_store_id_for_owner(db: Database, owner_id: uuid.UUID) -> uuid.UUID | None:
    async with db.system_transaction() as s:
        return await repository.find_store_id_by_owner(s, owner_id)


async def create_store(
    db: Database, *, owner_id: uuid.UUID, data: StoreCreate
) -> tuple[Store, SubscriptionStatus]:
    """Creates the owner's store with a free trial, and records it in the audit log."""
    now = datetime.now(UTC)
    trial_ends = now + timedelta(days=get_settings().trial_days)
    try:
        async with db.system_transaction() as s:
            store = await repository.add_store(s, owner_id=owner_id, **data.model_dump())
            trial = await repository.add_subscription(
                s,
                store_id=store.id,
                plan=SubscriptionPlan.TRIAL,
                starts_at=now,
                ends_at=trial_ends,
                notes="Free trial on sign-up",
            )
            # The store exists from here on, so the rest of the transaction can act for it.
            with store_context(store.id):
                await scope_to_current_store(s)
                audit.record(
                    s,
                    action="store.created",
                    entity_type="store",
                    entity_id=store.id,
                    actor_type=ActorType.OWNER,
                    actor_user_id=owner_id,
                    data={"name": store.name, "currency": store.currency},
                )
                await s.flush()
    except IntegrityError as exc:
        # One store per owner (SRS 3.1), enforced by a unique constraint so that two
        # simultaneous requests can't both create one.
        if violated_constraint(exc) == "uq_stores_owner_id":
            raise StoreAlreadyExists() from exc
        raise
    return store, subscription_status([trial], now, _grace())


async def get_current_store(db: Database) -> tuple[Store, SubscriptionStatus]:
    """The store of the current request or job, with its subscription status."""
    store_id = current_store_id()
    async with db.system_transaction() as s:
        store = await repository.get_store(s, store_id)
        periods = await repository.list_subscriptions(s, store_id)
    if store is None:
        raise StoreNotFound()
    return store, subscription_status(periods, datetime.now(UTC), _grace())


async def update_current_store(
    db: Database, *, actor_user_id: uuid.UUID, update: StoreUpdate
) -> tuple[Store, SubscriptionStatus]:
    """Changes the current store's settings and records what changed in the audit log."""
    requested = update.changes()
    async with db.store_transaction() as s:
        store = await repository.get_store(s, current_store_id(), for_update=True)
        if store is None:
            raise StoreNotFound()
        changes = audit.describe_changes(
            {field: getattr(store, field) for field in requested}, requested
        )
        if changes:  # untouched rows keep their updated_at
            for field in changes:
                setattr(store, field, requested[field])
            await s.flush()
            await s.refresh(store)
            audit.record(
                s,
                action="store.updated",
                entity_type="store",
                entity_id=store.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"changes": changes},
            )
        periods = await repository.list_subscriptions(s, store.id)
    return store, subscription_status(periods, datetime.now(UTC), _grace())


async def get_low_stock_threshold(db: Database) -> int:
    """Stock at or below this number counts as low for the current store."""
    async with db.store_transaction() as s:
        store = await repository.get_store(s, current_store_id())
    if store is None:
        raise StoreNotFound()
    return store.low_stock_threshold
