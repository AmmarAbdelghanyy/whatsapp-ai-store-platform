"""Shipping zones and fee quotes (SRS 4.6.5)."""

import asyncio
import uuid
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from app.core.db import Database
from app.modules.audit.models import AuditLog
from tests.api import Owner, assert_status, register, register_with_store

pytestmark = pytest.mark.integration

ZONES = "/api/v1/shipping/zones"


async def add_zone(client: AsyncClient, owner: Owner, **fields: Any) -> Response:
    body = {"governorate": "cairo", "fee": "50", "delivery_days_min": 1, "delivery_days_max": 2}
    return await client.post(ZONES, json=body | fields, headers=owner.headers)


async def get_quote(client: AsyncClient, owner: Owner, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/shipping/quote", params=params, headers=owner.headers)
    return assert_status(response, 200)


async def set_store(client: AsyncClient, owner: Owner, **settings: Any) -> dict[str, Any]:
    response = await client.patch("/api/v1/stores/me", json=settings, headers=owner.headers)
    return assert_status(response, 200)


async def test_governorates(client: AsyncClient) -> None:
    owner = await register_with_store(client)
    response = await client.get("/api/v1/shipping/governorates", headers=owner.headers)
    governorates = assert_status(response, 200)
    assert len(governorates) == 27
    assert governorates[0] == {"code": "cairo", "name_ar": "القاهرة", "name_en": "Cairo"}


async def test_owner_manages_zones(client: AsyncClient, owner_db: Database) -> None:
    owner = await register_with_store(client)
    cairo = assert_status(await add_zone(client, owner), 201)
    assert cairo["governorate"] == {"code": "cairo", "name_ar": "القاهرة", "name_en": "Cairo"}
    assert cairo["fee"] == "50.00"
    assert (cairo["delivery_days_min"], cairo["delivery_days_max"]) == (1, 2)
    no_days = {"delivery_days_min": None, "delivery_days_max": None}
    alexandria = await add_zone(client, owner, governorate="alexandria", fee="75.5", **no_days)
    assert_status(alexandria, 201)

    zones = assert_status(await client.get(ZONES, headers=owner.headers), 200)
    assert [z["governorate"]["code"] for z in zones] == ["alexandria", "cairo"]

    changed = assert_status(
        await client.patch(
            f"{ZONES}/{cairo['id']}",
            json={"fee": "45", "delivery_days_min": 2, "delivery_days_max": 3},
            headers=owner.headers,
        ),
        200,
    )
    assert (changed["fee"], changed["delivery_days_min"], changed["delivery_days_max"]) == (
        "45.00",
        2,
        3,
    )
    assert changed["updated_at"] > cairo["updated_at"]

    assert_status(await client.delete(f"{ZONES}/{cairo['id']}", headers=owner.headers), 204)
    zones = assert_status(await client.get(ZONES, headers=owner.headers), 200)
    assert [z["governorate"]["code"] for z in zones] == ["alexandria"]

    store = assert_status(await client.get("/api/v1/stores/me", headers=owner.headers), 200)
    async with owner_db.system_transaction() as s:
        entries = (
            await s.scalars(
                select(AuditLog)
                .where(
                    AuditLog.store_id == uuid.UUID(store["id"]),
                    AuditLog.entity_type == "shipping_zone",
                )
                .order_by(AuditLog.created_at)
            )
        ).all()
    assert [(e.action, e.actor_user_id) for e in entries] == [
        ("shipping_zone.created", owner.id),
        ("shipping_zone.created", owner.id),
        ("shipping_zone.updated", owner.id),
        ("shipping_zone.deleted", owner.id),
    ]
    assert entries[2].data["changes"]["fee"] == {"from": "50.00", "to": "45"}


async def test_one_zone_per_governorate(client: AsyncClient) -> None:
    owner = await register_with_store(client)
    responses = await asyncio.gather(*(add_zone(client, owner) for _ in range(3)))
    assert sorted(r.status_code for r in responses) == [201, 409, 409]
    conflict = next(r for r in responses if r.status_code == 409)
    assert conflict.json()["code"] == "shipping_zone_exists"


@pytest.mark.parametrize(
    "fields",
    [
        {"governorate": "atlantis"},
        {"governorate": "Cairo"},  # codes only; the agent maps what customers write
        {"fee": "-1"},
        {"fee": "1.234"},
        {"delivery_days_min": 1, "delivery_days_max": None},
        {"delivery_days_min": 4, "delivery_days_max": 2},
        {"store_id": str(uuid.uuid4())},
    ],
)
async def test_invalid_zones_are_rejected(client: AsyncClient, fields: dict) -> None:
    owner = await register_with_store(client)
    assert_status(await add_zone(client, owner, **fields), 422)


@pytest.mark.parametrize(
    "body",
    [
        {"fee": None},
        {"delivery_days_min": 3},  # the two are changed together
        {"governorate": "giza"},  # delete and add instead
    ],
)
async def test_invalid_zone_changes_are_rejected(client: AsyncClient, body: dict) -> None:
    owner = await register_with_store(client)
    zone = assert_status(await add_zone(client, owner), 201)
    response = await client.patch(f"{ZONES}/{zone['id']}", json=body, headers=owner.headers)
    assert_status(response, 422)


async def test_delivery_days_can_be_cleared(client: AsyncClient) -> None:
    owner = await register_with_store(client)
    zone = assert_status(await add_zone(client, owner), 201)
    response = await client.patch(
        f"{ZONES}/{zone['id']}",
        json={"delivery_days_min": None, "delivery_days_max": None},
        headers=owner.headers,
    )
    changed = assert_status(response, 200)
    assert (changed["delivery_days_min"], changed["delivery_days_max"]) == (None, None)


async def test_quote_follows_the_store_rules(client: AsyncClient) -> None:
    owner = await register_with_store(client)
    assert_status(await add_zone(client, owner), 201)

    # No default fee yet: only Cairo gets delivery.
    aswan = await get_quote(client, owner, governorate="aswan", subtotal="300")
    assert (aswan["delivers"], aswan["fee"], aswan["total"]) == (False, None, None)
    assert aswan["governorate"]["name_ar"] == "أسوان"

    cairo = await get_quote(client, owner, governorate="cairo", subtotal="300")
    assert cairo["delivers"] is True
    assert (cairo["source"], cairo["fee"], cairo["total"]) == ("zone", "50.00", "350.00")
    assert (cairo["delivery_days_min"], cairo["delivery_days_max"]) == (1, 2)

    await set_store(client, owner, default_shipping_fee="90", free_shipping_threshold="1000")
    aswan = await get_quote(client, owner, governorate="aswan", subtotal="300")
    assert (aswan["delivers"], aswan["source"], aswan["fee"]) == (True, "default", "90.00")

    big_order = await get_quote(client, owner, governorate="aswan", subtotal="1000")
    assert (big_order["free_shipping"], big_order["fee"], big_order["standard_fee"]) == (
        True,
        "0.00",
        "90.00",
    )
    assert big_order["total"] == "1000.00"

    no_subtotal = await get_quote(client, owner, governorate="cairo")
    assert (no_subtotal["fee"], no_subtotal["total"]) == ("50.00", None)
    assert no_subtotal["free_shipping_threshold"] == "1000.00"


@pytest.mark.parametrize(
    "params", [{}, {"governorate": "atlantis"}, {"governorate": "cairo", "subtotal": "-5"}]
)
async def test_invalid_quotes_are_rejected(client: AsyncClient, params: dict) -> None:
    owner = await register_with_store(client)
    response = await client.get("/api/v1/shipping/quote", params=params, headers=owner.headers)
    assert_status(response, 422)


async def test_each_store_has_its_own_zones(client: AsyncClient) -> None:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    zone = assert_status(await add_zone(client, alice), 201)

    assert assert_status(await client.get(ZONES, headers=bob.headers), 200) == []
    assert (await get_quote(client, bob, governorate="cairo"))["delivers"] is False
    for response in (
        await client.patch(f"{ZONES}/{zone['id']}", json={"fee": "1"}, headers=bob.headers),
        await client.delete(f"{ZONES}/{zone['id']}", headers=bob.headers),
    ):
        assert assert_status(response, 404)["code"] == "shipping_zone_not_found"
    # Bob can add his own Cairo zone: the one-per-governorate rule is per store.
    assert_status(await add_zone(client, bob), 201)


async def test_shipping_pages_need_a_store(client: AsyncClient) -> None:
    owner = await register(client)
    response = await client.get(ZONES, headers=owner.headers)
    assert assert_status(response, 403)["code"] == "store_required"
    assert_status(await client.get(ZONES), 401)
