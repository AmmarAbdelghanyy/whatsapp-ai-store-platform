"""Changing store settings (SRS 3.1): profile, working hours, fees, agent switch."""

import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from app.all_models import WhatsAppConnection
from app.core.db import Database
from app.modules.audit.models import AuditLog
from tests.api import Owner, assert_status, register_with_store
from tests.factories import connect_whatsapp

pytestmark = pytest.mark.integration


async def patch_store(client: AsyncClient, owner: Owner, body: dict) -> Response:
    return await client.patch("/api/v1/stores/me", json=body, headers=owner.headers)


async def store_id_of(client: AsyncClient, owner: Owner) -> uuid.UUID:
    store = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    return uuid.UUID(store["id"])


async def audit_entries(db: Database, store_id: str, action: str) -> list[AuditLog]:
    async with db.system_transaction() as s:
        rows = await s.scalars(
            select(AuditLog).where(
                AuditLog.store_id == uuid.UUID(store_id), AuditLog.action == action
            )
        )
        return list(rows)


async def test_owner_updates_store_settings(client: AsyncClient, owner_db: Database) -> None:
    owner = await register_with_store(client)
    await connect_whatsapp(owner_db, await store_id_of(client, owner))
    body = {
        "description": "Modest fashion in Nasr City",
        "contact_phone": "+20 100 123 4567",
        "working_hours": {"sat": [["10:00", "22:00"]], "fri": [["14:00", "23:00"]]},
        "default_shipping_fee": "60",
        "free_shipping_threshold": "1500",
        "low_stock_threshold": 5,
        "agent_enabled": True,
    }
    store = assert_status(await patch_store(client, owner, body), 200)

    assert store["description"] == "Modest fashion in Nasr City"
    assert store["working_hours"] == {"sat": [["10:00", "22:00"]], "fri": [["14:00", "23:00"]]}
    assert store["default_shipping_fee"] == "60.00"
    assert store["free_shipping_threshold"] == "1500.00"
    assert store["low_stock_threshold"] == 5
    assert store["agent_enabled"] is True
    assert store["name"] == "Mona's Closet"  # untouched fields stay the same
    assert store["updated_at"] > store["created_at"]

    again = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    assert again == store

    [entry] = await audit_entries(owner_db, store["id"], "store.updated")
    assert entry.actor_user_id == owner.id
    assert entry.data["changes"]["agent_enabled"] == {"from": False, "to": True}
    assert entry.data["changes"]["default_shipping_fee"] == {"from": None, "to": "60"}
    assert set(entry.data["changes"]) == set(body)


async def test_unchanged_values_are_not_audited(client: AsyncClient, owner_db: Database) -> None:
    owner = await register_with_store(client)
    before = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    after = assert_status(
        await patch_store(client, owner, {"name": before["name"], "default_shipping_fee": None}),
        200,
    )
    assert after["updated_at"] == before["updated_at"]
    assert await audit_entries(owner_db, before["id"], "store.updated") == []


async def test_optional_fields_can_be_cleared(client: AsyncClient) -> None:
    owner = await register_with_store(client)
    await patch_store(client, owner, {"address": "12 Abbas El Akkad"})
    store = assert_status(await patch_store(client, owner, {"address": None}), 200)
    assert store["address"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"name": None},
        {"currency": "EURO"},
        {"working_hours": {"sun": [["22:00", "10:00"]]}},
        {"low_stock_threshold": -1},
        {"owner_id": str(uuid.uuid4())},  # not a setting
        {"agent_enabled": "maybe"},
    ],
)
async def test_invalid_settings_are_rejected(client: AsyncClient, body: dict) -> None:
    owner = await register_with_store(client)
    assert_status(await patch_store(client, owner, body), 422)


async def test_each_owner_changes_only_their_own_store(client: AsyncClient) -> None:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    await patch_store(client, alice, {"name": "Alice Renamed"})
    bob_store = assert_status(await client.get("/api/v1/stores/me", headers=bob.headers), 200)
    assert bob_store["name"] == "Bob's Basics"


@pytest.mark.parametrize("number", [None, "disconnected"], ids=["no-number", "disconnected"])
async def test_the_agent_needs_a_connected_whatsapp_number(
    client: AsyncClient, owner_db: Database, number: str | None
) -> None:
    owner = await register_with_store(client)
    if number is not None:
        await connect_whatsapp(owner_db, await store_id_of(client, owner), status=number)

    response = await patch_store(client, owner, {"agent_enabled": True, "name": "Renamed"})

    assert assert_status(response, 409)["code"] == "whatsapp_not_connected"
    store = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    assert (store["agent_enabled"], store["name"]) == (False, "Mona's Closet")  # nothing saved


async def test_the_agent_can_always_be_switched_off(
    client: AsyncClient, owner_db: Database
) -> None:
    owner = await register_with_store(client)
    number = await connect_whatsapp(owner_db, await store_id_of(client, owner))
    assert_status(await patch_store(client, owner, {"agent_enabled": True}), 200)

    async with owner_db.system_transaction() as s:  # the number stops working
        await s.execute(
            update(WhatsAppConnection)
            .where(WhatsAppConnection.id == number.id)
            .values(status="disconnected", disconnected_at=datetime.now(UTC))
        )

    # Saving other settings with the switch still on is not "switching it on".
    still_on = assert_status(
        await patch_store(client, owner, {"agent_enabled": True, "low_stock_threshold": 4}), 200
    )
    assert (still_on["agent_enabled"], still_on["low_stock_threshold"]) == (True, 4)
    off = assert_status(await patch_store(client, owner, {"agent_enabled": False}), 200)
    assert off["agent_enabled"] is False
    refused = await patch_store(client, owner, {"agent_enabled": True})
    assert assert_status(refused, 409)["code"] == "whatsapp_not_connected"


async def test_another_stores_number_does_not_count(
    client: AsyncClient, owner_db: Database
) -> None:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    await connect_whatsapp(owner_db, await store_id_of(client, alice))
    response = await patch_store(client, bob, {"agent_enabled": True})
    assert assert_status(response, 409)["code"] == "whatsapp_not_connected"
