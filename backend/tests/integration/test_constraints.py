"""Database rules that protect data even if application code has a bug (SRS 7.3)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.all_models import (
    Customer,
    Handoff,
    Message,
    Order,
    OrderItem,
    PendingAction,
    ProductVariant,
    ShippingZone,
    User,
)
from app.core.db import Database
from tests.factories import TEST_ADDRESS, SeededStore, seed_store

pytestmark = pytest.mark.integration


def new_order(store: SeededStore, number: int, **overrides) -> Order:
    fields = dict(
        store_id=store.store_id,
        customer_id=store.customer_id,
        order_number=number,
        source="agent",
        currency="USD",
        subtotal=Decimal("100.00"),
        shipping_fee=Decimal("20.00"),
        total=Decimal("120.00"),
        delivery_governorate="cairo",
        delivery_address=TEST_ADDRESS,
    )
    fields.update(overrides)
    return Order(**fields)


async def test_order_cannot_use_another_stores_product(
    app_db: Database, owner_db: Database
) -> None:
    """Even if the agent passes a real variant id from another store, the insert fails."""
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")
    with pytest.raises(IntegrityError, match="fk_order_items_store_id_variant_id"):
        async with app_db.store_transaction(store_a.store_id) as s:
            s.add(
                OrderItem(
                    store_id=store_a.store_id,
                    order_id=store_a.order_id,
                    variant_id=store_b.variant_id,
                    product_name="Stolen",
                    variant_options={},
                    unit_price=Decimal("1.00"),
                    quantity=1,
                    line_total=Decimal("1.00"),
                )
            )


async def test_order_cannot_belong_to_another_stores_customer(
    app_db: Database, owner_db: Database
) -> None:
    store_a = await seed_store(owner_db, "Store A")
    store_b = await seed_store(owner_db, "Store B")
    with pytest.raises(IntegrityError, match="fk_orders_store_id_customer_id"):
        async with app_db.store_transaction(store_a.store_id) as s:
            s.add(new_order(store_a, 2, customer_id=store_b.customer_id))


async def test_stock_cannot_go_below_zero(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="stock_non_negative"):
        async with app_db.store_transaction(store.store_id) as s:
            await s.execute(
                update(ProductVariant)
                .where(ProductVariant.id == store.variant_id)
                .values(stock_quantity=ProductVariant.stock_quantity - 6)  # only 5 in stock
            )


async def test_conditional_stock_update_reports_out_of_stock(
    app_db: Database, owner_db: Database
) -> None:
    """The pattern the orders service uses: no row updated means not enough stock."""
    store = await seed_store(owner_db)
    async with app_db.store_transaction(store.store_id) as s:

        def take(qty: int):
            return (
                update(ProductVariant)
                .where(ProductVariant.id == store.variant_id, ProductVariant.stock_quantity >= qty)
                .values(stock_quantity=ProductVariant.stock_quantity - qty)
            )

        assert (await s.execute(take(3))).rowcount == 1
        assert (await s.execute(take(3))).rowcount == 0  # only 2 left
        variant = await s.get(ProductVariant, store.variant_id)
        await s.refresh(variant)
        assert variant.stock_quantity == 2


async def test_duplicate_whatsapp_message_is_rejected(app_db: Database, owner_db: Database) -> None:
    """A webhook delivered twice can't store the same message twice."""
    store = await seed_store(owner_db)
    wamid = f"wamid.{uuid.uuid4().hex}"

    def msg() -> Message:
        return Message(
            store_id=store.store_id,
            conversation_id=store.conversation_id,
            direction="inbound",
            sender_type="customer",
            body="Hello",
            channel_message_id=wamid,
        )

    async with app_db.store_transaction(store.store_id) as s:
        s.add(msg())
    with pytest.raises(IntegrityError, match="uq_messages_store_id_channel_message_id"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(msg())


async def test_customer_phone_is_unique_within_a_store(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="uq_customers_store_id_wa_phone"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(Customer(store_id=store.store_id, wa_phone=store.wa_phone))


async def test_order_total_must_equal_subtotal_plus_shipping(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="total_matches"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(new_order(store, 2, total=Decimal("999.00")))


async def test_same_confirmation_cannot_create_two_orders(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    key = str(uuid.uuid4())
    async with app_db.store_transaction(store.store_id) as s:
        s.add(new_order(store, 2, idempotency_key=key))
    with pytest.raises(IntegrityError, match="uq_orders_store_id_idempotency_key"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(new_order(store, 3, idempotency_key=key))


async def test_order_numbers_are_unique_per_store(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)  # already has order 1
    with pytest.raises(IntegrityError, match="uq_orders_store_id_order_number"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(new_order(store, 1))


async def test_cancelled_orders_need_a_cancellation_time(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="cancelled_matches_status"):
        async with app_db.store_transaction(store.store_id) as s:
            await s.execute(
                update(Order).where(Order.id == store.order_id).values(status="cancelled")
            )


async def test_only_one_open_handoff_per_conversation(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)

    def handoff() -> Handoff:
        return Handoff(
            store_id=store.store_id,
            conversation_id=store.conversation_id,
            reason="customer_request",
        )

    async with app_db.store_transaction(store.store_id) as s:
        s.add(handoff())
    with pytest.raises(IntegrityError, match="uq_handoffs_one_open_per_conversation"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(handoff())


async def test_only_one_pending_action_per_conversation(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)

    def proposal() -> PendingAction:
        return PendingAction(
            store_id=store.store_id,
            conversation_id=store.conversation_id,
            action_type="create_order",
            payload={},
            summary="2 x hoodie",
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )

    async with app_db.store_transaction(store.store_id) as s:
        s.add(proposal())
    with pytest.raises(IntegrityError, match="uq_pending_actions_one_pending_per_conversation"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(proposal())


async def test_status_values_are_checked(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="ck_orders_status_valid"):
        async with app_db.store_transaction(store.store_id) as s:
            await s.execute(update(Order).where(Order.id == store.order_id).values(status="lost"))


async def test_emails_are_stored_lowercase(app_db: Database) -> None:
    with pytest.raises(IntegrityError, match="email_lowercase"):
        async with app_db.system_transaction() as s:
            s.add(User(email="Owner@Example.com", password_hash="x", full_name="Owner"))


async def test_one_shipping_zone_per_governorate(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)  # already delivers to Cairo
    with pytest.raises(IntegrityError, match="uq_shipping_zones_store_id_governorate"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(ShippingZone(store_id=store.store_id, governorate="cairo", fee=Decimal("60")))


@pytest.mark.parametrize(
    ("days_min", "days_max", "constraint"),
    [
        (2, None, "delivery_days_both_or_neither"),
        (3, 1, "delivery_days_range"),
        (-1, 2, "delivery_days_range"),
    ],
)
async def test_delivery_days_must_make_sense(
    app_db: Database, owner_db: Database, days_min: int, days_max: int | None, constraint: str
) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match=constraint):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(
                ShippingZone(
                    store_id=store.store_id,
                    governorate="giza",
                    fee=Decimal("60"),
                    delivery_days_min=days_min,
                    delivery_days_max=days_max,
                )
            )


async def test_governorates_must_be_known_codes(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="ck_shipping_zones_governorate_valid"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(ShippingZone(store_id=store.store_id, governorate="Giza", fee=Decimal("60")))
    with pytest.raises(IntegrityError, match="ck_orders_delivery_governorate_valid"):
        async with app_db.store_transaction(store.store_id) as s:
            s.add(new_order(store, 2, delivery_governorate="atlantis"))
