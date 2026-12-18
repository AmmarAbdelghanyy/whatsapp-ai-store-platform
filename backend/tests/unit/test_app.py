import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.tenancy import NoStoreContextError, current_store_id, store_context
from app.main import create_app


async def test_live_health_check() -> None:
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        response = await c.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_store_context_is_required() -> None:
    with pytest.raises(NoStoreContextError):
        current_store_id()


def test_store_context_sets_and_restores() -> None:
    outer, inner = uuid.uuid4(), uuid.uuid4()
    with store_context(outer):
        assert current_store_id() == outer
        with store_context(inner):
            assert current_store_id() == inner
        assert current_store_id() == outer
    with pytest.raises(NoStoreContextError):
        current_store_id()
