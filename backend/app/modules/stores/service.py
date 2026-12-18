"""Store creation, the current store's profile, and subscriptions (SRS 4.1, 4.12)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.channels.whatsapp import service as whatsapp
from app.core.config import get_settings
from app.core.db import Database, scope_to_current_store, violated_constraint
from app.core.errors import ConflictError, NotFoundError
from app.core.orm import ActorType
from app.core.tenancy import current_store_id, store_context
from app.modules.audit import service as audit
from app.modules.stores import repository
from app.modules.stores.models import Store, SubscriptionPlan
from app.modules.stores.schemas import StoreCreate, StoreUpdate
from app.modules.stores.subscriptions import SubscriptionStatus, new_period, subscription_status


class StoreAlreadyExists(ConflictError):
    code = "store_exists"
    message = "You already have a store. Each account has one store."


class StoreNotFound(NotFoundError):
    code = "store_not_found"
    message = "Store not found."


class WhatsAppNotConnected(ConflictError):
    code = "whatsapp_not_connected"
    message = "Connect a WhatsApp number before switching the AI agent on."


def _grace() -> timedelta:
    return timedelta(days=get_settings().subscription_grace_days)


async def find_store_id_for_owner(db: Database, owner_id: uuid.UUID) -> uuid.UUID | None:
    async with db.system_transaction() as s:
        return await repository.find_store_id_by_owner(s, owner_id)


async def create_store(
    db: Database, *, owner_id: uuid.UUID, data: StoreCreate
) -> tuple[Store, SubscriptionStatus]:
    """Creates the owner's store and records it in the audit log.

    The store starts without a subscription: the platform operator activates one
    (SRS 3.3, 4.12). Until then the dashboard works but the AI agent doesn't answer.
    """
    try:
        async with db.system_transaction() as s:
            store = await repository.add_store(s, owner_id=owner_id, **data.model_dump())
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
    return store, subscription_status([], datetime.now(UTC), _grace())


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
    """Changes the current store's settings and records what changed in the audit log.

    The AI agent answers on WhatsApp, so it can be switched on only while the store has a
    connected number (SRS 4.1). Switching it off is always allowed.
    """
    requested = update.changes()
    async with db.store_transaction() as s:
        store = await repository.get_store(s, current_store_id(), for_update=True)
        if store is None:
            raise StoreNotFound()
        switching_on = requested.get("agent_enabled") is True and not store.agent_enabled
        if switching_on and not await whatsapp.has_connected_number(db):
            raise WhatsAppNotConnected()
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


async def get_shipping_defaults(db: Database) -> tuple[Decimal | None, Decimal | None]:
    """The current store's fee for governorates without a shipping zone, and its
    free-shipping threshold (SRS 4.6.5). Either can be empty."""
    async with db.store_transaction() as s:
        store = await repository.get_store(s, current_store_id())
    if store is None:
        raise StoreNotFound()
    return store.default_shipping_fee, store.free_shipping_threshold


async def get_low_stock_threshold(db: Database) -> int:
    """Stock at or below this number counts as low for the current store."""
    async with db.store_transaction() as s:
        store = await repository.get_store(s, current_store_id())
    if store is None:
        raise StoreNotFound()
    return store.low_stock_threshold


@dataclass(frozen=True)
class SubscriptionChange:
    action: str  # "subscription.activated" or "subscription.extended"
    plan: SubscriptionPlan
    starts_at: datetime
    ends_at: datetime
    before: SubscriptionStatus
    after: SubscriptionStatus


async def extend_subscription(
    db: Database,
    *,
    plan: SubscriptionPlan,
    count: int = 1,
    days: int | None = None,
    note: str | None = None,
) -> SubscriptionChange:
    """Activates or extends the current store's subscription. Used by the platform
    operator's commands, since the MVP has no billing (SRS 3.3, 4.12).

    It counts as an activation when the agent was not allowed to answer before (no
    subscription yet, or expired), and as an extension otherwise. Either way it is
    written to the store's audit log with actor "operator".
    """
    now = datetime.now(UTC)
    store_id = current_store_id()
    async with db.store_transaction() as s:
        # Locking the store makes two extensions of the same store run one after the other,
        # so the second one joins on to the first.
        store = await repository.get_store(s, store_id, for_update=True)
        if store is None:
            raise StoreNotFound()
        periods = list(await repository.list_subscriptions(s, store_id))
        before = subscription_status(periods, now, _grace())
        starts_at, ends_at = new_period(plan, current=before, now=now, count=count, days=days)
        period = await repository.add_subscription(
            s, store_id=store_id, plan=plan, starts_at=starts_at, ends_at=ends_at, notes=note
        )
        after = subscription_status([*periods, period], now, _grace())
        action = "subscription.extended" if before.agent_allowed else "subscription.activated"
        audit.record(
            s,
            action=action,
            entity_type="subscription",
            entity_id=period.id,
            actor_type=ActorType.OPERATOR,
            data={
                "plan": plan.value,
                "starts_at": starts_at.isoformat(),
                "ends_at": ends_at.isoformat(),
                "note": note,
            },
        )
    return SubscriptionChange(action, plan, starts_at, ends_at, before, after)
