"""Shipping zones and fee quotes: /api/v1/shipping/...

Every endpoint here runs for the logged-in owner's store: the router-level dependency
sets the store context, so no endpoint can forget it.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUserDep, DbDep, get_current_store
from app.core.fields import Money
from app.core.governorates import Governorate
from app.modules.shipping import service
from app.modules.shipping.schemas import (
    GovernorateOut,
    QuoteOut,
    ZoneCreate,
    ZoneOut,
    ZoneUpdate,
)

router = APIRouter(prefix="/shipping", tags=["shipping"], dependencies=[Depends(get_current_store)])


@router.get("/governorates")
async def list_governorates() -> list[GovernorateOut]:
    """Egypt's 27 governorates with their codes and Arabic and English names."""
    return [GovernorateOut.of(governorate) for governorate in Governorate]


@router.get("/zones")
async def list_zones(db: DbDep) -> list[ZoneOut]:
    """The store's shipping zones. Governorates without one use the default fee from the
    store settings, or get no delivery if it is empty."""
    return await service.list_zones(db)


@router.post("/zones", status_code=status.HTTP_201_CREATED)
async def create_zone(body: ZoneCreate, user: CurrentUserDep, db: DbDep) -> ZoneOut:
    """Adds the fee and delivery time for one governorate."""
    return await service.create_zone(db, actor_user_id=user.id, data=body)


@router.patch("/zones/{zone_id}")
async def update_zone(
    zone_id: uuid.UUID, body: ZoneUpdate, user: CurrentUserDep, db: DbDep
) -> ZoneOut:
    return await service.update_zone(db, actor_user_id=user.id, zone_id=zone_id, update=body)


@router.delete("/zones/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_zone(zone_id: uuid.UUID, user: CurrentUserDep, db: DbDep) -> None:
    await service.delete_zone(db, actor_user_id=user.id, zone_id=zone_id)


@router.get("/quote")
async def quote(
    db: DbDep,
    governorate: Governorate,
    subtotal: Annotated[
        Money | None, Query(description="The order subtotal, to apply free shipping")
    ] = None,
) -> QuoteOut:
    """What a delivery to this governorate costs, worked out exactly as for orders."""
    return QuoteOut.build(await service.quote(db, governorate, subtotal))
