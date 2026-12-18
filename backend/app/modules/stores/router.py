"""The owner's store: /api/v1/stores/..."""

from fastapi import APIRouter, status

from app.api.deps import CurrentStoreDep, CurrentUserDep, DbDep
from app.modules.stores import service
from app.modules.stores.schemas import StoreCreate, StoreOut, StoreUpdate

router = APIRouter(prefix="/stores", tags=["stores"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_store(body: StoreCreate, user: CurrentUserDep, db: DbDep) -> StoreOut:
    """Creates the logged-in owner's store (one per account). The AI agent can answer
    customers once the platform operator activates a subscription (SRS 4.12)."""
    store, subscription = await service.create_store(db, owner_id=user.id, data=body)
    return StoreOut.build(store, subscription)


@router.get("/me")
async def get_my_store(_: CurrentStoreDep, db: DbDep) -> StoreOut:
    """The logged-in owner's store and its subscription status."""
    store, subscription = await service.get_current_store(db)
    return StoreOut.build(store, subscription)


@router.patch("/me")
async def update_my_store(
    body: StoreUpdate, user: CurrentUserDep, _: CurrentStoreDep, db: DbDep
) -> StoreOut:
    """Changes store settings: profile, working hours, default shipping fee, free-shipping
    threshold, low-stock threshold and the AI agent switch. Only the fields sent are
    changed."""
    store, subscription = await service.update_current_store(db, actor_user_id=user.id, update=body)
    return StoreOut.build(store, subscription)
