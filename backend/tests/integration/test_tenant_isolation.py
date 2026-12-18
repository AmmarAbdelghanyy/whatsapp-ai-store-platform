"""One store can never read or change another store's data (SRS 7.1).

All checks connect as the restricted application role, exactly like the API and worker.
"""

from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.all_models import Customer, Product
from app.core.db import Database
from app.core.tenancy import NoStoreContextError, store_context
from tests.factories import seed_store

pytestmark = pytest.mark.integration

# Every table under RLS, checked one by one.
STORE_TABLES = [
    "audit_logs",
    "conversations",
    "customer_addresses",
    "customers",
    "handoffs",
    "inventory_movements",
    "knowledge_chunks",
    "knowledge_documents",
    "messages",
    "notifications",
    "order_items",
    "orders",
    "pending_actions",
    "product_variants",
    "products",
    "shipping_zones",
]


async def count_rows_for_store(session, table: str, store_id) -> int:
    result = await session.execute(
        text(f"SELECT count(*) FROM {table} WHERE store_id = :sid"), {"sid": store_id}
    )
    return result.scalar_one()


@pytest.mark.parametrize("table", STORE_TABLES)
async def test_store_sees_only_its_own_rows(
    app_db: Database, owner_db: Database, table: str
) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")

    async with app_db.store_transaction(store_a.store_id) as s:
        # Store A sees its own rows...
        assert await count_rows_for_store(s, table, store_a.store_id) >= 1
        # ...every row it can see belongs to it...
        foreign = await s.execute(
            text(f"SELECT count(*) FROM {table} WHERE store_id <> :sid"), {"sid": store_a.store_id}
        )
        assert foreign.scalar_one() == 0
        # ...and store B's rows are invisible even when asked for by id.
        assert await count_rows_for_store(s, table, store_b.store_id) == 0


async def test_without_a_store_nothing_is_visible(app_db: Database, owner_db: Database) -> None:
    await seed_store(owner_db)
    async with app_db.system_transaction() as s:
        for table in STORE_TABLES:
            count = (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
            assert count == 0, f"{table} leaked {count} rows without a store set"


async def test_store_setting_does_not_leak_to_the_next_transaction(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    async with app_db.store_transaction(store.store_id) as s:
        assert (await s.execute(select(func.count()).select_from(Product))).scalar_one() == 1
    # Same connection pool, new transaction, no store: must see nothing.
    async with app_db.system_transaction() as s:
        assert (await s.execute(select(func.count()).select_from(Product))).scalar_one() == 0


async def test_cannot_insert_rows_for_another_store(app_db: Database, owner_db: Database) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")
    with pytest.raises(DBAPIError, match="row-level security"):
        async with app_db.store_transaction(store_a.store_id) as s:
            s.add(Product(store_id=store_b.store_id, name="Injected", base_price=Decimal("1")))


async def test_cannot_update_or_delete_another_stores_rows(
    app_db: Database, owner_db: Database
) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")

    async with app_db.store_transaction(store_a.store_id) as s:
        updated = await s.execute(
            update(Product).where(Product.id == store_b.product_id).values(name="Hacked")
        )
        deleted = await s.execute(delete(Customer).where(Customer.id == store_b.customer_id))
        assert updated.rowcount == 0
        assert deleted.rowcount == 0

    async with app_db.store_transaction(store_b.store_id) as s:
        product = await s.get(Product, store_b.product_id)
        customer = await s.get(Customer, store_b.customer_id)
        assert product is not None and product.name == "Black hoodie"
        assert customer is not None


async def test_cannot_move_a_row_to_another_store(app_db: Database, owner_db: Database) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")
    with pytest.raises(DBAPIError, match="row-level security"):
        async with app_db.store_transaction(store_a.store_id) as s:
            await s.execute(
                update(Product)
                .where(Product.id == store_a.product_id)
                .values(store_id=store_b.store_id)
            )


async def test_store_transaction_uses_the_current_store_context(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    with store_context(store.store_id):
        async with app_db.store_transaction() as s:
            customers = (await s.execute(select(Customer))).scalars().all()
    assert [c.id for c in customers] == [store.customer_id]


async def test_store_transaction_refuses_to_run_without_a_store(app_db: Database) -> None:
    with pytest.raises(NoStoreContextError):
        async with app_db.store_transaction():
            pass


async def test_same_whatsapp_number_is_a_separate_customer_per_store(
    app_db: Database, owner_db: Database
) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B", wa_phone=store_a.wa_phone)

    async with app_db.store_transaction(store_b.store_id) as s:
        found = (
            (await s.execute(select(Customer).where(Customer.wa_phone == store_a.wa_phone)))
            .scalars()
            .all()
        )
    assert [c.id for c in found] == [store_b.customer_id]
