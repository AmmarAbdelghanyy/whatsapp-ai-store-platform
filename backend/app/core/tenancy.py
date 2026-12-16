"""The current store (tenant) for the code that is running.

Only trusted code sets it: the authentication dependency for dashboard requests, and the
webhook handler after it looks up the store from the receiving WhatsApp number. Services
read it; they never take a store id from a request body or from the LLM.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_current_store_id: ContextVar[uuid.UUID | None] = ContextVar("current_store_id", default=None)


class NoStoreContextError(RuntimeError):
    """Store-scoped code ran without a store being set."""


def current_store_id() -> uuid.UUID:
    store_id = _current_store_id.get()
    if store_id is None:
        raise NoStoreContextError("No store is set for this request or job.")
    return store_id


@contextmanager
def store_context(store_id: uuid.UUID) -> Iterator[None]:
    """Run the enclosed code on behalf of one store."""
    token = _current_store_id.set(store_id)
    try:
        yield
    finally:
        _current_store_id.reset(token)
