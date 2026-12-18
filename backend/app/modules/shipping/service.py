"""Shipping zones and fee quotes (SRS 4.6.5).

All functions act on the current store. Zone changes are written to the audit log
(SRS 7.6). The store's default fee and free-shipping threshold are store settings
(PATCH /api/v1/stores/me).
"""

import uuid
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.core.db import Database, violated_constraint
from app.core.errors import ConflictError, NotFoundError
from app.core.governorates import Governorate
from app.core.orm import ActorType
from app.modules.audit import service as audit
from app.modules.shipping import repository
from app.modules.shipping.models import ShippingZone
from app.modules.shipping.quote import ShippingQuote, quote_shipping
from app.modules.shipping.schemas import ZoneCreate, ZoneOut, ZoneUpdate
from app.modules.stores import service as stores_service


class ZoneNotFound(NotFoundError):
    code = "shipping_zone_not_found"
    message = "Shipping zone not found."


class ZoneExists(ConflictError):
    code = "shipping_zone_exists"
    message = "This governorate already has a shipping zone. Change that one instead."


_ONE_ZONE_PER_GOVERNORATE = "uq_shipping_zones_store_id_governorate"


def _terms(zone: ShippingZone) -> dict[str, object]:
    return {
        "governorate": zone.governorate,
        "fee": str(zone.fee),
        "delivery_days_min": zone.delivery_days_min,
        "delivery_days_max": zone.delivery_days_max,
    }


async def list_zones(db: Database) -> list[ZoneOut]:
    async with db.store_transaction() as s:
        zones = await repository.list_zones(s)
    return [ZoneOut.build(zone) for zone in zones]


async def create_zone(db: Database, *, actor_user_id: uuid.UUID, data: ZoneCreate) -> ZoneOut:
    try:
        async with db.store_transaction() as s:
            zone = await repository.add_zone(
                s,
                governorate=data.governorate.value,
                fee=data.fee,
                delivery_days_min=data.delivery_days_min,
                delivery_days_max=data.delivery_days_max,
            )
            audit.record(
                s,
                action="shipping_zone.created",
                entity_type="shipping_zone",
                entity_id=zone.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data=_terms(zone),
            )
    except IntegrityError as exc:
        # The unique constraint decides, so two simultaneous requests can't both add one.
        if violated_constraint(exc) == _ONE_ZONE_PER_GOVERNORATE:
            raise ZoneExists() from exc
        raise
    return ZoneOut.build(zone)


async def update_zone(
    db: Database, *, actor_user_id: uuid.UUID, zone_id: uuid.UUID, update: ZoneUpdate
) -> ZoneOut:
    requested = update.changes()
    async with db.store_transaction() as s:
        zone = await repository.get_zone(s, zone_id, for_update=True)
        if zone is None:
            raise ZoneNotFound()
        changes = audit.describe_changes(
            {field: getattr(zone, field) for field in requested}, requested
        )
        if changes:  # untouched rows keep their updated_at
            for field in changes:
                setattr(zone, field, requested[field])
            await s.flush()
            await s.refresh(zone)
            audit.record(
                s,
                action="shipping_zone.updated",
                entity_type="shipping_zone",
                entity_id=zone.id,
                actor_type=ActorType.OWNER,
                actor_user_id=actor_user_id,
                data={"governorate": zone.governorate, "changes": changes},
            )
    return ZoneOut.build(zone)


async def delete_zone(db: Database, *, actor_user_id: uuid.UUID, zone_id: uuid.UUID) -> None:
    """Removes a zone. Past orders keep the fee they were charged."""
    async with db.store_transaction() as s:
        zone = await repository.get_zone(s, zone_id, for_update=True)
        if zone is None:
            raise ZoneNotFound()
        audit.record(
            s,
            action="shipping_zone.deleted",
            entity_type="shipping_zone",
            entity_id=zone.id,
            actor_type=ActorType.OWNER,
            actor_user_id=actor_user_id,
            data=_terms(zone),
        )
        await repository.delete_zone(s, zone)


async def quote(
    db: Database, governorate: Governorate, subtotal: Decimal | None = None
) -> ShippingQuote:
    """The shipping fee the current store charges for a delivery to `governorate`. Orders
    and the agent's get_shipping_fee tool use this, so every figure comes from one place."""
    default_fee, threshold = await stores_service.get_shipping_defaults(db)
    async with db.store_transaction() as s:
        zone = await repository.find_zone(s, governorate.value)
    return quote_shipping(
        governorate,
        zone=zone,
        default_fee=default_fee,
        free_shipping_threshold=threshold,
        subtotal=subtotal,
    )
