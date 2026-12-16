"""End to end: a logged-in owner's requests only ever reach their own store's data.

A small probe endpoint is added to the real app. Like every future store endpoint, it
takes the store from `CurrentStoreDep` and reads data through `store_transaction()`
without passing a store id, so this tests the whole chain: token, owner, store, store
context, row-level security.
"""

import asyncio
import uuid
from decimal import Decimal

import pytest
from fastapi import APIRouter, FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.api.deps import CurrentStoreDep, DbDep
from app.core.db import Database
from app.core.errors import NotFoundError
from app.core.tenancy import NoStoreContextError, current_store_id
from app.modules.catalog.models import Product
from tests.api import Owner, assert_status, register, register_with_store

pytestmark = pytest.mark.integration

probe = APIRouter(prefix="/api/v1/_probe")


@probe.get("/products")
async def list_products(store_id: CurrentStoreDep, db: DbDep) -> dict:
    async with db.store_transaction() as s:
        names = (await s.scalars(select(Product.name).order_by(Product.name))).all()
        await asyncio.sleep(0.01)  # let concurrent requests interleave
    return {"store_id": str(store_id), "context": str(current_store_id()), "products": names}


@probe.get("/products/{product_id}")
async def get_product(product_id: uuid.UUID, _: CurrentStoreDep, db: DbDep) -> dict:
    async with db.store_transaction() as s:
        product = await s.get(Product, product_id)
    if product is None:
        raise NotFoundError()
    return {"name": product.name}


@pytest.fixture
def api_app(api_app: FastAPI) -> FastAPI:
    api_app.include_router(probe)
    return api_app


async def store_id_of(client: AsyncClient, owner: Owner) -> uuid.UUID:
    me = assert_status(await client.get("/api/v1/auth/me", headers=owner.headers), 200)
    return uuid.UUID(me["store_id"])


async def add_products(db: Database, store_id: uuid.UUID, *names: str) -> list[uuid.UUID]:
    products = [Product(store_id=store_id, name=n, base_price=Decimal("100")) for n in names]
    async with db.store_transaction(store_id) as s:
        s.add_all(products)
    return [p.id for p in products]


@pytest.fixture
async def two_stores(client: AsyncClient, owner_db: Database) -> dict:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    alice_store, bob_store = await store_id_of(client, alice), await store_id_of(client, bob)
    alice_products = await add_products(owner_db, alice_store, "Abaya", "Scarf")
    bob_products = await add_products(owner_db, bob_store, "T-shirt")
    return {
        "alice": (alice, alice_store, alice_products),
        "bob": (bob, bob_store, bob_products),
    }


async def test_each_owner_sees_only_their_store(client: AsyncClient, two_stores: dict) -> None:
    for owner, store_id, _ in two_stores.values():
        body = assert_status(
            await client.get("/api/v1/_probe/products", headers=owner.headers), 200
        )
        assert body["store_id"] == body["context"] == str(store_id)
    alice, bob = two_stores["alice"][0], two_stores["bob"][0]
    alice_view = await client.get("/api/v1/_probe/products", headers=alice.headers)
    bob_view = await client.get("/api/v1/_probe/products", headers=bob.headers)
    assert alice_view.json()["products"] == ["Abaya", "Scarf"]
    assert bob_view.json()["products"] == ["T-shirt"]


async def test_guessing_another_stores_id_finds_nothing(
    client: AsyncClient, two_stores: dict
) -> None:
    alice = two_stores["alice"][0]
    alice_product, bob_product = two_stores["alice"][2][0], two_stores["bob"][2][0]
    own = await client.get(f"/api/v1/_probe/products/{alice_product}", headers=alice.headers)
    assert assert_status(own, 200) == {"name": "Abaya"}
    other = await client.get(f"/api/v1/_probe/products/{bob_product}", headers=alice.headers)
    assert_status(other, 404)


async def test_concurrent_requests_from_different_stores_stay_separate(
    client: AsyncClient, two_stores: dict
) -> None:
    alice, bob = two_stores["alice"][0], two_stores["bob"][0]
    owners = [alice, bob] * 10
    responses = await asyncio.gather(
        *(client.get("/api/v1/_probe/products", headers=o.headers) for o in owners)
    )
    for owner, response in zip(owners, responses, strict=True):
        expected = ["Abaya", "Scarf"] if owner is alice else ["T-shirt"]
        assert assert_status(response, 200)["products"] == expected


async def test_store_context_ends_with_the_request(client: AsyncClient, two_stores: dict) -> None:
    alice = two_stores["alice"][0]
    assert_status(await client.get("/api/v1/_probe/products", headers=alice.headers), 200)
    with pytest.raises(NoStoreContextError):
        current_store_id()


async def test_owner_without_a_store_cannot_reach_store_data(client: AsyncClient) -> None:
    owner = await register(client)
    response = await client.get("/api/v1/_probe/products", headers=owner.headers)
    assert assert_status(response, 403)["code"] == "store_required"


async def test_anonymous_requests_cannot_reach_store_data(client: AsyncClient) -> None:
    assert_status(await client.get("/api/v1/_probe/products"), 401)
