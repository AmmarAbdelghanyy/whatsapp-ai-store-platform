"""Products and variants through the real API (SRS 4.2)."""

import uuid

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from app.core.db import Database
from app.modules.audit.models import AuditLog
from app.modules.catalog.models import InventoryMovement
from tests.api import (
    Owner,
    assert_status,
    create_product,
    product_payload,
    register,
    register_with_store,
)
from tests.factories import add_order_for_variant

pytestmark = pytest.mark.integration

PRODUCTS = "/api/v1/products"


def variant_url(product: dict, variant: dict) -> str:
    return f"{PRODUCTS}/{product['id']}/variants/{variant['id']}"


async def get(client: AsyncClient, owner: Owner, url: str, **params: object) -> Response:
    return await client.get(url, headers=owner.headers, params=params)


async def audit_actions(db: Database, entity_id: str) -> list[str]:
    async with db.system_transaction() as s:
        rows = await s.scalars(
            select(AuditLog.action)
            .where(AuditLog.entity_id == uuid.UUID(entity_id))
            .order_by(AuditLog.created_at)
        )
        return list(rows)


async def movement_count(db: Database, variant_ids: list[str]) -> int:
    async with db.system_transaction() as s:
        count = await s.scalar(
            select(func.count()).where(
                InventoryMovement.variant_id.in_([uuid.UUID(v) for v in variant_ids])
            )
        )
        return count or 0


@pytest.fixture
async def owner(client: AsyncClient) -> Owner:
    return await register_with_store(client)


@pytest.fixture
async def store_id(client: AsyncClient, owner: Owner) -> uuid.UUID:
    me = assert_status(await client.get("/api/v1/auth/me", headers=owner.headers), 200)
    return uuid.UUID(me["store_id"])


# --- Creating and reading ----------------------------------------------------------


async def test_create_product_with_variants(
    client: AsyncClient, owner: Owner, owner_db: Database
) -> None:
    product = await create_product(client, owner)

    assert product["name"] == "Oversized hoodie"
    assert product["attributes"] == {"material": "cotton", "fit": "oversized"}
    assert product["base_price"] == "450.00"
    assert product["total_stock"] == 7
    medium, large = product["variants"]
    assert medium["options"] == {"size": "M"} and medium["stock_quantity"] == 5
    assert medium["effective_price"] == "450.00" and medium["price"] is None
    assert large["low_stock"] is True and medium["low_stock"] is False  # store level is 3

    history = assert_status(
        await get(client, owner, f"{variant_url(product, medium)}/stock-history"), 200
    )
    assert [(h["delta"], h["reason"], h["actor_user_id"]) for h in history] == [
        (5, "initial", str(owner.id))
    ]
    assert await audit_actions(owner_db, product["id"]) == ["product.created"]

    fetched = assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 200)
    assert fetched == product


async def test_simple_product_with_one_plain_variant(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(
        client, owner, variants=[{"options": {}, "price": "99.50", "stock_quantity": 0}]
    )
    [variant] = product["variants"]
    assert variant["options"] == {} and variant["sku"] is None
    assert variant["effective_price"] == "99.50"  # its own price wins over the base price
    assert variant["low_stock"] is True


async def test_list_search_filter_and_paginate(client: AsyncClient, owner: Owner) -> None:
    hoodie = await create_product(client, owner)
    abaya = await create_product(
        client,
        owner,
        name="Black abaya",
        description="Linen, 100% handmade",
        category="Abayas",
        variants=[{"sku": "ABY-001", "options": {"size": "S"}}],
    )
    await create_product(client, owner, name="Old scarf", category="Scarves", is_active=False)

    def names(response: Response) -> list[str]:
        return [p["name"] for p in assert_status(response, 200)["items"]]

    page = assert_status(await get(client, owner, PRODUCTS, limit=2), 200)
    assert page["total"] == 3 and len(page["items"]) == 2
    assert page["items"][0]["name"] == "Old scarf"  # newest first
    assert names(await get(client, owner, PRODUCTS, limit=2, offset=2)) == ["Oversized hoodie"]

    assert names(await get(client, owner, PRODUCTS, q="ABAYA")) == ["Black abaya"]
    assert names(await get(client, owner, PRODUCTS, q="aby-0")) == ["Black abaya"]  # by SKU
    assert names(await get(client, owner, PRODUCTS, q="100%")) == ["Black abaya"]
    assert names(await get(client, owner, PRODUCTS, q="%")) == ["Black abaya"]  # literal %
    assert names(await get(client, owner, PRODUCTS, category="hoodies")) == ["Oversized hoodie"]
    assert names(await get(client, owner, PRODUCTS, is_active=False)) == ["Old scarf"]
    assert len(names(await get(client, owner, PRODUCTS, is_active=True))) == 2

    categories = assert_status(await get(client, owner, f"{PRODUCTS}/categories"), 200)
    assert categories == ["Abayas", "Hoodies", "Scarves"]
    assert {hoodie["id"], abaya["id"]} <= {
        p["id"] for p in assert_status(await get(client, owner, PRODUCTS), 200)["items"]
    }


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
async def test_bad_paging_is_rejected(client: AsyncClient, owner: Owner, params: dict) -> None:
    assert_status(await get(client, owner, PRODUCTS, **params), 422)


async def test_missing_products_and_variants(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner)
    other = await create_product(client, owner, name="Other")
    missing = await get(client, owner, f"{PRODUCTS}/{uuid.uuid4()}")
    assert assert_status(missing, 404)["code"] == "product_not_found"
    # A real variant id, but under the wrong product.
    wrong_parent = await get(
        client, owner, f"{variant_url(other, product['variants'][0])}/stock-history"
    )
    assert assert_status(wrong_parent, 404)["code"] == "variant_not_found"


# --- Updating ----------------------------------------------------------------------


async def test_update_product(client: AsyncClient, owner: Owner, owner_db: Database) -> None:
    product = await create_product(client, owner)
    response = await client.patch(
        f"{PRODUCTS}/{product['id']}",
        json={"name": "Hoodie v2", "base_price": "500", "category": None, "is_active": False},
        headers=owner.headers,
    )
    updated = assert_status(response, 200)
    assert updated["name"] == "Hoodie v2"
    assert updated["category"] is None
    assert updated["is_active"] is False
    assert updated["variants"][0]["effective_price"] == "500.00"  # follows the base price
    assert updated["description"] == product["description"]
    assert await audit_actions(owner_db, product["id"]) == ["product.created", "product.updated"]


async def test_add_update_and_delete_variants(
    client: AsyncClient, owner: Owner, owner_db: Database
) -> None:
    product = await create_product(client, owner)
    added = await client.post(
        f"{PRODUCTS}/{product['id']}/variants",
        json={"options": {"size": "XL", "Color": "Grey"}, "price": "480", "stock_quantity": 4},
        headers=owner.headers,
    )
    xl = assert_status(added, 201)
    assert xl["options"] == {"size": "XL", "color": "Grey"}
    assert xl["effective_price"] == "480.00"
    assert [v["position"] for v in product["variants"]] + [xl["position"]] == [0, 1, 2]

    changed = await client.patch(
        variant_url(product, xl), json={"price": None, "sku": "HD-XL"}, headers=owner.headers
    )
    assert assert_status(changed, 200)["effective_price"] == "450.00"

    deleted = await client.delete(variant_url(product, xl), headers=owner.headers)
    assert_status(deleted, 204)
    remaining = assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 200)
    assert [v["options"]["size"] for v in remaining["variants"]] == ["M", "L"]
    assert await movement_count(owner_db, [xl["id"]]) == 0
    assert await audit_actions(owner_db, xl["id"]) == [
        "variant.created",
        "variant.updated",
        "variant.deleted",
    ]


async def test_stock_is_not_editable_directly(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner)
    response = await client.patch(
        variant_url(product, product["variants"][0]),
        json={"stock_quantity": 100},
        headers=owner.headers,
    )
    assert_status(response, 422)


async def test_variant_options_are_unique_per_product(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner)
    duplicate = await client.post(
        f"{PRODUCTS}/{product['id']}/variants",
        json={"options": {"SIZE": "M"}},
        headers=owner.headers,
    )
    assert assert_status(duplicate, 409)["code"] == "variant_exists"
    medium, large = product["variants"]
    clash = await client.patch(
        variant_url(product, large), json={"options": {"size": "M"}}, headers=owner.headers
    )
    assert assert_status(clash, 409)["code"] == "variant_exists"


async def test_sku_is_unique_within_a_store(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner)
    sku = product["variants"][0]["sku"]
    response = await client.post(
        PRODUCTS,
        json=product_payload(name="Copy", variants=[{"sku": sku, "options": {}}]),
        headers=owner.headers,
    )
    assert assert_status(response, 409)["code"] == "sku_taken"
    names = [p["name"] for p in assert_status(await get(client, owner, PRODUCTS), 200)["items"]]
    assert names == ["Oversized hoodie"]  # the failed product was not half-created


async def test_low_stock_follows_the_store_setting(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner)  # M: 5, L: 2
    await client.patch("/api/v1/stores/me", json={"low_stock_threshold": 5}, headers=owner.headers)
    medium, large = assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 200)[
        "variants"
    ]
    assert medium["low_stock"] is True and large["low_stock"] is True

    hidden = await client.patch(
        variant_url(product, large), json={"is_active": False}, headers=owner.headers
    )
    assert assert_status(hidden, 200)["low_stock"] is False  # inactive variants don't alert
    refreshed = assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 200)
    assert refreshed["total_stock"] == 5  # only active variants count


# --- Deleting ----------------------------------------------------------------------


async def test_delete_a_product_that_was_never_ordered(
    client: AsyncClient, owner: Owner, owner_db: Database
) -> None:
    product = await create_product(client, owner)
    assert_status(await client.delete(f"{PRODUCTS}/{product['id']}", headers=owner.headers), 204)
    assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 404)
    assert await movement_count(owner_db, [v["id"] for v in product["variants"]]) == 0
    assert await audit_actions(owner_db, product["id"]) == ["product.created", "product.deleted"]


async def test_ordered_products_are_deactivated_not_deleted(
    client: AsyncClient, owner: Owner, owner_db: Database, store_id: uuid.UUID
) -> None:
    product = await create_product(client, owner)
    medium, large = product["variants"]
    await add_order_for_variant(owner_db, store_id, uuid.UUID(medium["id"]))

    response = await client.delete(f"{PRODUCTS}/{product['id']}", headers=owner.headers)
    assert assert_status(response, 409)["code"] == "product_has_orders"
    variant = await client.delete(variant_url(product, medium), headers=owner.headers)
    assert assert_status(variant, 409)["code"] == "variant_has_orders"

    # Nothing was removed, including stock history and the audit trail.
    still_there = assert_status(await get(client, owner, f"{PRODUCTS}/{product['id']}"), 200)
    assert len(still_there["variants"]) == 2
    assert await movement_count(owner_db, [medium["id"], large["id"]]) == 2
    assert await audit_actions(owner_db, product["id"]) == ["product.created"]

    # The way out: deactivate it. A variant that was never ordered can still be deleted.
    hidden = await client.patch(
        f"{PRODUCTS}/{product['id']}", json={"is_active": False}, headers=owner.headers
    )
    assert assert_status(hidden, 200)["is_active"] is False
    assert_status(await client.delete(variant_url(product, large), headers=owner.headers), 204)


async def test_the_last_variant_cannot_be_deleted(client: AsyncClient, owner: Owner) -> None:
    product = await create_product(client, owner, variants=[{"options": {}}])
    response = await client.delete(
        variant_url(product, product["variants"][0]), headers=owner.headers
    )
    assert assert_status(response, 409)["code"] == "last_variant"


# --- Access ------------------------------------------------------------------------


async def test_catalog_needs_a_login_and_a_store(client: AsyncClient) -> None:
    assert_status(await client.get(PRODUCTS), 401)
    owner = await register(client)
    response = await client.get(PRODUCTS, headers=owner.headers)
    assert assert_status(response, 403)["code"] == "store_required"


async def test_owners_cannot_see_or_touch_other_stores_products(client: AsyncClient) -> None:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    product = await create_product(client, alice, category="Abayas")
    variant = product["variants"][0]
    url = f"{PRODUCTS}/{product['id']}"

    attempts = [
        client.get(url, headers=bob.headers),
        client.patch(url, json={"name": "Hacked"}, headers=bob.headers),
        client.delete(url, headers=bob.headers),
        client.post(f"{url}/variants", json={"options": {"size": "XS"}}, headers=bob.headers),
        client.patch(variant_url(product, variant), json={"price": "1"}, headers=bob.headers),
        client.delete(variant_url(product, variant), headers=bob.headers),
        client.post(
            f"{variant_url(product, variant)}/stock", json={"set_to": 0}, headers=bob.headers
        ),
        client.get(f"{variant_url(product, variant)}/stock-history", headers=bob.headers),
    ]
    for attempt in attempts:
        assert_status(await attempt, 404)

    bob_view = assert_status(await get(client, bob, PRODUCTS), 200)
    assert bob_view["items"] == [] and bob_view["total"] == 0
    assert assert_status(await get(client, bob, f"{PRODUCTS}/categories"), 200) == []
    unchanged = assert_status(await get(client, alice, url), 200)
    assert unchanged == product


async def test_each_store_can_use_the_same_sku(client: AsyncClient) -> None:
    alice = await register_with_store(client, "Alice's Abayas")
    bob = await register_with_store(client, "Bob's Basics")
    same_sku = [{"sku": "TSHIRT-01", "options": {}}]
    await create_product(client, alice, variants=same_sku)
    await create_product(client, bob, variants=same_sku)
