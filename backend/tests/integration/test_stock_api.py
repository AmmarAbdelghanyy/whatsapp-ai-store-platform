"""Stock changes: restock, removal and counted corrections, each one in the history."""

import asyncio

import pytest
from httpx import AsyncClient, Response

from tests.api import Owner, assert_status, create_product, register_with_store

pytestmark = pytest.mark.integration


@pytest.fixture
async def owner(client: AsyncClient) -> Owner:
    return await register_with_store(client)


@pytest.fixture
async def medium(client: AsyncClient, owner: Owner) -> str:
    """URL of the size M variant, which starts with 5 in stock."""
    product = await create_product(client, owner)
    return f"/api/v1/products/{product['id']}/variants/{product['variants'][0]['id']}"


async def change(client: AsyncClient, owner: Owner, url: str, **body: object) -> Response:
    return await client.post(f"{url}/stock", json=body, headers=owner.headers)


async def history(client: AsyncClient, owner: Owner, url: str) -> list[dict]:
    return assert_status(await client.get(f"{url}/stock-history", headers=owner.headers), 200)


async def test_restock_remove_and_count(client: AsyncClient, owner: Owner, medium: str) -> None:
    restocked = assert_status(
        await change(client, owner, medium, delta=10, note="Supplier delivery"), 200
    )
    assert restocked["variant"]["stock_quantity"] == 15
    assert restocked["movement"]["delta"] == 10
    assert restocked["movement"]["reason"] == "restock"
    assert restocked["movement"]["note"] == "Supplier delivery"
    assert restocked["movement"]["actor_type"] == "owner"
    assert restocked["movement"]["actor_user_id"] == str(owner.id)

    removed = assert_status(await change(client, owner, medium, delta=-3, note="Damaged"), 200)
    assert removed["variant"]["stock_quantity"] == 12
    assert removed["movement"]["reason"] == "adjustment"

    counted = assert_status(await change(client, owner, medium, set_to=7), 200)
    assert counted["variant"]["stock_quantity"] == 7
    assert counted["movement"]["delta"] == -5  # the difference is recorded, not the total

    lines = await history(client, owner, medium)
    assert [(m["delta"], m["reason"]) for m in lines] == [
        (-5, "adjustment"),
        (-3, "adjustment"),
        (10, "restock"),
        (5, "initial"),
    ]
    assert sum(m["delta"] for m in lines) == counted["variant"]["stock_quantity"]


async def test_counting_the_same_total_records_nothing(
    client: AsyncClient, owner: Owner, medium: str
) -> None:
    same = assert_status(await change(client, owner, medium, set_to=5), 200)
    assert same["movement"] is None
    assert len(await history(client, owner, medium)) == 1


async def test_stock_cannot_go_below_zero(client: AsyncClient, owner: Owner, medium: str) -> None:
    response = await change(client, owner, medium, delta=-6)
    body = assert_status(response, 409)
    assert body["code"] == "insufficient_stock"
    assert body["detail"] == "Only 5 in stock, so 6 can't be removed."
    assert len(await history(client, owner, medium)) == 1


async def test_stock_crossing_the_low_stock_level(
    client: AsyncClient, owner: Owner, medium: str
) -> None:
    low = assert_status(await change(client, owner, medium, delta=-2), 200)
    assert low["variant"]["low_stock"] is True  # 3 left, store level is 3
    back = assert_status(await change(client, owner, medium, delta=1), 200)
    assert back["variant"]["low_stock"] is False


async def test_simultaneous_restocks_are_all_counted(
    client: AsyncClient, owner: Owner, medium: str
) -> None:
    responses = await asyncio.gather(*(change(client, owner, medium, delta=1) for _ in range(10)))
    assert all(r.status_code == 200 for r in responses)
    lines = await history(client, owner, medium)
    assert len(lines) == 11
    assert sum(m["delta"] for m in lines) == 15
    # The stored total matches too: counting 15 changes nothing.
    final = assert_status(await change(client, owner, medium, set_to=15), 200)
    assert final["variant"]["stock_quantity"] == 15 and final["movement"] is None


async def test_simultaneous_removals_never_oversell(
    client: AsyncClient, owner: Owner, medium: str
) -> None:
    responses = await asyncio.gather(*(change(client, owner, medium, delta=-1) for _ in range(8)))
    assert sorted(r.status_code for r in responses) == [200] * 5 + [409] * 3
    final = assert_status(await change(client, owner, medium, set_to=0), 200)
    assert final["variant"]["stock_quantity"] == 0 and final["movement"] is None
    assert sum(m["delta"] for m in await history(client, owner, medium)) == 0
