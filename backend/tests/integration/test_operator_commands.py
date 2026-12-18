"""The platform operator's subscription commands (SRS 3.3, 4.12)."""

import io
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import Database
from app.modules.audit.models import AuditLog
from app.modules.stores.models import Subscription
from app.modules.stores.subscriptions import add_months
from app.ops.__main__ import parse_args, run
from tests.api import assert_status, create_store, register

pytestmark = pytest.mark.integration

BACKEND_DIR = Path(__file__).resolve().parents[2]


async def ops(db: Database, *argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = await run(parse_args(argv), db, out, err)
    return code, out.getvalue(), err.getvalue()


async def new_store(client: AsyncClient) -> tuple[str, str, dict]:
    owner = await register(client)
    store = await create_store(client, owner)
    return owner.email, store["id"], owner.headers


async def subscription_seen_by_owner(client: AsyncClient, headers: dict) -> dict:
    return assert_status(await client.get("/api/v1/stores/me", headers=headers), 200)[
        "subscription"
    ]


async def test_activating_a_new_store(
    client: AsyncClient, app_db: Database, owner_db: Database
) -> None:
    email, store_id, headers = await new_store(client)
    before = datetime.now(UTC)

    code, out, err = await ops(
        app_db,
        *["subscription", "extend", "--owner-email", email.upper(), "--plan", "monthly"],
        *["--note", "Paid in cash"],
    )

    assert (code, err) == (0, "")
    assert out.startswith("subscription.activated: monthly from ")
    assert "State:        active (the AI agent may answer)" in out

    seen = await subscription_seen_by_owner(client, headers)
    assert seen["state"] == "active"
    assert seen["plan"] == "monthly"
    assert seen["agent_allowed"] is True
    ends_at = datetime.fromisoformat(seen["ends_at"])
    assert add_months(before, 1) <= ends_at <= add_months(datetime.now(UTC), 1)

    async with owner_db.system_transaction() as s:
        entries = (
            await s.scalars(select(AuditLog).where(AuditLog.store_id == uuid.UUID(store_id)))
        ).all()
    activation = entries[-1]
    assert (activation.action, activation.actor_type, activation.actor_user_id) == (
        "subscription.activated",
        "operator",
        None,
    )
    assert activation.data["plan"] == "monthly"
    assert activation.data["note"] == "Paid in cash"


async def test_extending_joins_on_to_the_current_period(
    client: AsyncClient, app_db: Database, owner_db: Database
) -> None:
    email, store_id, headers = await new_store(client)
    await ops(app_db, "subscription", "extend", "--owner-email", email, "--plan", "monthly")
    first_end = datetime.fromisoformat(
        (await subscription_seen_by_owner(client, headers))["ends_at"]
    )

    code, out, _ = await ops(
        app_db, "subscription", "extend", "--store-id", store_id, "--plan", "yearly"
    )

    assert code == 0
    assert out.startswith("subscription.extended: yearly from ")
    seen = await subscription_seen_by_owner(client, headers)
    assert datetime.fromisoformat(seen["ends_at"]) == add_months(first_end, 12)
    assert seen["plan"] == "monthly"  # the current period is still the monthly one
    async with owner_db.system_transaction() as s:
        periods = (
            await s.scalars(
                select(Subscription)
                .where(Subscription.store_id == uuid.UUID(store_id))
                .order_by(Subscription.starts_at)
            )
        ).all()
    assert [p.plan for p in periods] == ["monthly", "yearly"]
    assert periods[1].starts_at == periods[0].ends_at


async def test_reactivating_an_expired_store_starts_now(
    client: AsyncClient, app_db: Database, owner_db: Database
) -> None:
    email, store_id, headers = await new_store(client)
    long_ago = datetime.now(UTC) - timedelta(days=60)
    async with owner_db.system_transaction() as s:
        s.add(
            Subscription(
                store_id=uuid.UUID(store_id),
                plan="monthly",
                starts_at=long_ago,
                ends_at=long_ago + timedelta(days=30),
            )
        )
    assert (await subscription_seen_by_owner(client, headers))["state"] == "expired"

    code, out, _ = await ops(
        app_db, "subscription", "extend", "--owner-email", email, "--plan", "trial", "--days", "7"
    )

    assert code == 0
    assert out.startswith("subscription.activated: trial from ")
    seen = await subscription_seen_by_owner(client, headers)
    assert seen["state"] == "active"
    days_left = datetime.fromisoformat(seen["ends_at"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < days_left <= timedelta(days=7)


async def test_show(client: AsyncClient, app_db: Database) -> None:
    email, store_id, _ = await new_store(client)
    code, out, _ = await ops(app_db, "subscription", "show", "--owner-email", email)
    assert code == 0
    assert f"Store:        Mona's Closet ({store_id})" in out
    assert "State:        none (the AI agent is off)" in out


@pytest.mark.parametrize(
    "who", [["--owner-email", "nobody@example.com"], ["--store-id", str(uuid.uuid4())]]
)
async def test_unknown_store(app_db: Database, who: list[str]) -> None:
    code, out, err = await ops(app_db, "subscription", "show", *who)
    assert code == 1
    assert out == ""
    assert err.strip() in {"No store found for that owner email.", "Store not found."}


@pytest.mark.parametrize(
    "argv",
    [
        ["subscription", "extend", "--owner-email", "a@b.c", "--plan", "trial"],
        ["subscription", "extend", "--owner-email", "a@b.c", "--plan", "monthly", "--days", "30"],
        ["subscription", "extend", "--owner-email", "a@b.c", "--plan", "weekly"],
        ["subscription", "extend", "--plan", "monthly"],
        ["subscription", "extend", "--owner-email", "a@b.c", "--plan", "yearly", "--count", "0"],
    ],
    ids=["trial-without-days", "days-on-monthly", "unknown-plan", "no-store", "zero-count"],
)
def test_bad_arguments_are_refused(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse_args(argv)
    assert exit_info.value.code == 2


def test_the_module_runs_as_a_command() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.ops", "subscription", "extend", "--help"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0
    assert "--plan {trial,monthly,yearly}" in result.stdout
