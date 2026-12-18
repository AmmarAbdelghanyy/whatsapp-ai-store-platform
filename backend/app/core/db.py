"""Database engine and transactions.

Every query on store data runs inside `store_transaction()`. It sets the PostgreSQL setting
`app.current_store_id` for that transaction only, and the row-level security policies use
it to hide every other store's rows. Without it, store tables return no rows at all.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.core.tenancy import current_store_id

_SET_STORE = text("SELECT set_config('app.current_store_id', :store_id, true)")


def violated_constraint(exc: DBAPIError) -> str | None:
    """Name of the constraint a failed statement broke, e.g. "uq_users_email". Services use
    it to turn a database rule into a clear error instead of checking first and racing."""
    driver_error = exc.orig.__cause__ if exc.orig is not None else None
    return getattr(driver_error, "constraint_name", None)


async def scope_to_current_store(session: AsyncSession) -> None:
    """Limits the rest of this transaction to the store in the current context.

    `store_transaction()` does this for you. Call it directly only when a transaction
    starts before the store exists, for example right after creating a store.
    """
    # `true` makes the setting local to this transaction, so a pooled connection never
    # carries one store's id into the next request.
    await session.execute(_SET_STORE, {"store_id": str(current_store_id())})


class Database:
    def __init__(self, url: str) -> None:
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def store_transaction(
        self, store_id: uuid.UUID | None = None
    ) -> AsyncIterator[AsyncSession]:
        """A transaction that can only see and write one store's rows.

        Uses the store from the current context unless one is passed explicitly.
        Commits when the block ends normally and rolls back on an exception.
        """
        sid = store_id if store_id is not None else current_store_id()
        async with self._sessions() as session, session.begin():
            await session.execute(_SET_STORE, {"store_id": str(sid)})
            yield session

    @asynccontextmanager
    async def system_transaction(self) -> AsyncIterator[AsyncSession]:
        """A transaction with no store set.

        Store tables return no rows here. Use it only for the routing tables that are read
        before the store is known: users, auth_sessions, stores, subscriptions and the
        WhatsApp tables.
        """
        async with self._sessions() as session, session.begin():
            yield session

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()


@lru_cache
def get_database() -> Database:
    return Database(get_settings().database_url)
