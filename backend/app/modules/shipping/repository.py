"""Queries on shipping zones. Every function runs inside a store transaction, so row-level
security limits it to the current store."""

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import current_store_id
from app.modules.shipping.models import ShippingZone


async def list_zones(session: AsyncSession) -> Sequence[ShippingZone]:
    return (await session.scalars(select(ShippingZone).order_by(ShippingZone.governorate))).all()


async def get_zone(
    session: AsyncSession, zone_id: uuid.UUID, *, for_update: bool = False
) -> ShippingZone | None:
    return await session.get(ShippingZone, zone_id, with_for_update=for_update)


async def find_zone(session: AsyncSession, governorate: str) -> ShippingZone | None:
    return await session.scalar(select(ShippingZone).where(ShippingZone.governorate == governorate))


async def add_zone(
    session: AsyncSession,
    *,
    governorate: str,
    fee: Decimal,
    delivery_days_min: int | None,
    delivery_days_max: int | None,
) -> ShippingZone:
    zone = ShippingZone(
        store_id=current_store_id(),
        governorate=governorate,
        fee=fee,
        delivery_days_min=delivery_days_min,
        delivery_days_max=delivery_days_max,
    )
    session.add(zone)
    await session.flush()
    await session.refresh(zone)  # load created_at and updated_at
    return zone


async def delete_zone(session: AsyncSession, zone: ShippingZone) -> None:
    await session.delete(zone)
    await session.flush()
