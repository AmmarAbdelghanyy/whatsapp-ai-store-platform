"""The database keeps order statuses and their timestamps consistent (SRS 4.6.1).

The orders service decides which transitions are allowed. These constraints are the safety
net if a bug ever skips it.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.all_models import Order
from app.core.db import Database
from tests.factories import seed_store

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


async def set_order(app_db: Database, owner_db: Database, **values: Any) -> None:
    store = await seed_store(owner_db)  # order 1 starts as NEW
    async with app_db.store_transaction(store.store_id) as s:
        await s.execute(update(Order).where(Order.id == store.order_id).values(**values))


@pytest.mark.parametrize(
    "values",
    [
        {"status": "confirmed", "confirmed_at": NOW},
        {"status": "shipped", "confirmed_at": NOW, "shipped_at": NOW},
        {"status": "delivered", "confirmed_at": NOW, "shipped_at": NOW, "delivered_at": NOW},
        {"status": "rejected", "rejected_at": NOW, "status_reason": "Out of stock"},
        {"status": "cancelled", "cancelled_at": NOW, "cancelled_by": "customer"},
        # The owner may still cancel after confirming.
        {"status": "cancelled", "confirmed_at": NOW, "cancelled_at": NOW, "cancelled_by": "owner"},
    ],
    ids=["confirmed", "shipped", "delivered", "rejected", "customer-cancel", "owner-cancel"],
)
async def test_each_status_with_its_timestamps_is_accepted(
    app_db: Database, owner_db: Database, values: dict[str, Any]
) -> None:
    await set_order(app_db, owner_db, **values)


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"status": "confirmed"}, "confirmed_at_matches_status"),
        ({"status": "new", "confirmed_at": NOW}, "confirmed_at_matches_status"),
        ({"status": "shipped", "confirmed_at": NOW}, "shipped_at_matches_status"),
        (
            {"status": "delivered", "confirmed_at": NOW, "shipped_at": NOW},
            "delivered_at_matches_status",
        ),
        ({"status": "rejected"}, "rejected_at_matches_status"),
        (
            {"status": "rejected", "rejected_at": NOW, "confirmed_at": NOW},
            "confirmed_at_matches_status",
        ),
        ({"status": "cancelled", "cancelled_at": NOW}, "cancelled_matches_status"),
        ({"status": "cancelled", "cancelled_by": "owner"}, "cancelled_matches_status"),
        ({"cancelled_by": "customer"}, "cancelled_matches_status"),
        ({"status": "cancelled", "cancelled_at": NOW, "cancelled_by": "bot"}, "cancelled_by_valid"),
    ],
    ids=[
        "confirmed-without-time",
        "new-with-confirmed-time",
        "shipped-without-time",
        "delivered-without-time",
        "rejected-without-time",
        "rejected-after-confirming",
        "cancelled-without-who",
        "cancelled-without-time",
        "new-with-canceller",
        "unknown-canceller",
    ],
)
async def test_status_and_timestamps_must_agree(
    app_db: Database, owner_db: Database, values: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        await set_order(app_db, owner_db, **values)


async def test_customer_cannot_cancel_an_order_the_owner_confirmed(
    app_db: Database, owner_db: Database
) -> None:
    with pytest.raises(IntegrityError, match="customer_cancels_only_new"):
        await set_order(
            app_db,
            owner_db,
            status="cancelled",
            confirmed_at=NOW,
            cancelled_at=NOW,
            cancelled_by="customer",
        )


async def test_old_status_names_are_rejected(app_db: Database, owner_db: Database) -> None:
    with pytest.raises(IntegrityError, match="ck_orders_status_valid"):
        await set_order(app_db, owner_db, status="placed")
