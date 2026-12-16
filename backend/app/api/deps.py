"""Request dependencies: database, current user and current store.

`CurrentStore` is what makes store isolation automatic for dashboard endpoints: it finds
the logged-in owner's store in the database (never from the request) and sets the store
context for the rest of the request. Every `store_transaction()` the services open then
sees only that store's rows.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.db import Database, get_database
from app.core.errors import PermissionDeniedError
from app.core.tenancy import store_context
from app.modules.identity import service as identity_service
from app.modules.stores import service as stores_service


def get_db() -> Database:
    return get_database()


DbDep = Annotated[Database, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False, description="Access token from /api/v1/auth/login")


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    session_id: uuid.UUID
    email: str
    full_name: str
    store_id: uuid.UUID | None


class StoreRequired(PermissionDeniedError):
    code = "store_required"
    message = "Create your store first."


async def get_current_user(
    db: DbDep, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> CurrentUser:
    if credentials is None:
        raise identity_service.InvalidSession("Log in to continue.")
    user = await identity_service.authenticate(db, credentials.credentials)
    store_id = await stores_service.find_store_id_for_owner(db, user.id)
    return CurrentUser(user.id, user.session_id, user.email, user.full_name, store_id)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


async def get_current_store(user: CurrentUserDep) -> AsyncIterator[uuid.UUID]:
    """The logged-in owner's store, set as the store context until the request ends."""
    if user.store_id is None:
        raise StoreRequired()
    with store_context(user.store_id):
        yield user.store_id


CurrentStoreDep = Annotated[uuid.UUID, Depends(get_current_store)]
