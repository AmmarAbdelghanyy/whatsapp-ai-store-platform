"""Creating the owner's store and reading its subscription status (SRS 4.1, 4.12)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import Database
from app.modules.audit.models import AuditLog
from app.modules.stores.models import Subscription
from tests.api import assert_status, create_store, register

pytestmark = pytest.mark.integration


async def test_new_store_waits_for_the_operator_to_activate_a_subscription(
    client: AsyncClient,
) -> None:
    owner = await register(client)
    store = await create_store(client, owner, name="  Mona's Closet ", currency="egp")

    assert store["name"] == "Mona's Closet"
    assert store["currency"] == "EGP"
    assert store["timezone"] == "Africa/Cairo"
    assert store["business_type"] == "clothing"
    assert store["agent_enabled"] is False  # the owner switches the agent on when ready
    # No shipping outside zones and no free shipping until the owner sets them up.
    assert store["default_shipping_fee"] is None
    assert store["free_shipping_threshold"] is None

    # No automatic trial: the platform operator activates subscriptions (SRS 4.12).
    assert store["subscription"] == {
        "state": "none",
        "plan": None,
        "ends_at": None,
        "grace_ends_at": None,
        "agent_allowed": False,
    }

    me = assert_status(await client.get("/api/v1/auth/me", headers=owner.headers), 200)
    assert me["store_id"] == store["id"]
    mine = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    assert mine == store


async def test_store_creation_is_audited(client: AsyncClient, owner_db: Database) -> None:
    owner = await register(client)
    store = await create_store(client, owner)
    async with owner_db.system_transaction() as s:
        entries = (
            await s.scalars(select(AuditLog).where(AuditLog.store_id == uuid.UUID(store["id"])))
        ).all()
    assert [(e.action, e.actor_type, e.actor_user_id) for e in entries] == [
        ("store.created", "owner", owner.id)
    ]


async def test_one_store_per_owner(client: AsyncClient) -> None:
    owner = await register(client)
    await create_store(client, owner)
    second = await client.post(
        "/api/v1/stores", json={"name": "Second", "currency": "EGP"}, headers=owner.headers
    )
    assert assert_status(second, 409)["code"] == "store_exists"


async def test_simultaneous_store_creation_makes_one_store(client: AsyncClient) -> None:
    owner = await register(client)
    responses = await asyncio.gather(
        *(
            client.post(
                "/api/v1/stores", json={"name": "Race", "currency": "EGP"}, headers=owner.headers
            )
            for _ in range(3)
        )
    )
    assert sorted(r.status_code for r in responses) == [201, 409, 409]


async def test_store_pages_need_a_store(client: AsyncClient) -> None:
    owner = await register(client)
    response = await client.get("/api/v1/stores/me", headers=owner.headers)
    assert assert_status(response, 403)["code"] == "store_required"


async def test_store_pages_need_a_login(client: AsyncClient) -> None:
    assert_status(await client.get("/api/v1/stores/me"), 401)
    assert_status(await client.post("/api/v1/stores", json={"name": "X", "currency": "EGP"}), 401)


@pytest.mark.parametrize(
    "fields", [{"currency": "EURO"}, {"timezone": "Mars/Olympus"}, {"contact_email": "nope"}]
)
async def test_invalid_store_is_rejected(client: AsyncClient, fields: dict) -> None:
    owner = await register(client)
    payload = {"name": "Shop", "currency": "EGP"} | fields
    assert_status(await client.post("/api/v1/stores", json=payload, headers=owner.headers), 422)


@pytest.mark.parametrize(
    ("ended_days_ago", "state", "agent_allowed"),
    [(2, "grace", True), (8, "expired", False)],
)
async def test_period_end_then_grace_period_then_expiry(
    client: AsyncClient,
    owner_db: Database,
    ended_days_ago: int,
    state: str,
    agent_allowed: bool,
) -> None:
    owner = await register(client)
    store = await create_store(client, owner)
    ended = datetime.now(UTC) - timedelta(days=ended_days_ago)
    async with owner_db.system_transaction() as s:
        s.add(
            Subscription(
                store_id=uuid.UUID(store["id"]),
                plan="monthly",
                starts_at=ended - timedelta(days=30),
                ends_at=ended,
            )
        )

    mine = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    assert mine["subscription"]["state"] == state
    assert mine["subscription"]["agent_allowed"] is agent_allowed
    # The owner keeps dashboard access either way (SRS 4.12).
