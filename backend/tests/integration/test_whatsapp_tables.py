"""Database rules for WhatsApp numbers, claim codes and templates (SRS 6.2, 6.4, 6.5)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.all_models import ClaimCode, Message, WhatsAppConnection, WhatsAppTemplate
from app.core.db import Database
from tests.factories import random_phone, seed_store

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


def connection(**overrides: Any) -> WhatsAppConnection:
    fields: dict[str, Any] = dict(
        phone_number=random_phone(),
        phone_number_id=f"pnid-{uuid.uuid4().hex}",
        waba_id="waba-team",
        access_token_encrypted="encrypted-token",
        connection_method="claim_code",
    )
    fields.update(overrides)
    return WhatsAppConnection(**fields)


async def add(db: Database, *rows: Any) -> None:
    async with db.system_transaction() as s:
        for row in rows:
            s.add(row)
            await s.flush()


async def test_a_new_number_waits_unassigned(app_db: Database) -> None:
    number = connection()
    await add(app_db, number)
    assert number.status == "available"
    assert number.store_id is None


async def test_a_connected_number_needs_a_store_and_a_time(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    await add(app_db, connection(store_id=store.store_id, status="connected", connected_at=NOW))
    with pytest.raises(IntegrityError, match="store_matches_status"):
        await add(app_db, connection(status="connected", connected_at=NOW))
    other = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="connected_at_set"):
        await add(app_db, connection(store_id=other.store_id, status="connected"))


async def test_an_available_number_belongs_to_no_store(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)
    with pytest.raises(IntegrityError, match="store_matches_status"):
        await add(app_db, connection(store_id=store.store_id))


async def test_a_store_has_at_most_one_number(app_db: Database, owner_db: Database) -> None:
    store = await seed_store(owner_db)
    await add(app_db, connection(store_id=store.store_id, status="connected", connected_at=NOW))
    with pytest.raises(IntegrityError, match="uq_whatsapp_connections_store_id"):
        await add(app_db, connection(store_id=store.store_id, status="connected", connected_at=NOW))


@pytest.mark.parametrize("column", ["phone_number", "phone_number_id"])
async def test_a_number_is_recorded_once(app_db: Database, column: str) -> None:
    first = connection()
    await add(app_db, first)
    with pytest.raises(IntegrityError, match=f"uq_whatsapp_connections_{column}"):
        await add(app_db, connection(**{column: getattr(first, column)}))


async def test_embedded_signup_numbers_never_wait_to_be_claimed(app_db: Database) -> None:
    with pytest.raises(IntegrityError, match="only_claim_code_numbers_wait"):
        await add(app_db, connection(connection_method="embedded_signup"))


async def test_phone_numbers_are_digits_only(app_db: Database) -> None:
    with pytest.raises(IntegrityError, match="phone_number_digits"):
        await add(app_db, connection(phone_number="+20 100 123 4567"))


async def test_a_number_has_at_most_one_open_claim_code(app_db: Database) -> None:
    number = connection()
    await add(app_db, number)

    def code(**overrides: Any) -> ClaimCode:
        return ClaimCode(
            connection_id=number.id,
            code_hash=f"hash-{uuid.uuid4().hex}",
            expires_at=NOW + timedelta(hours=72),
            **overrides,
        )

    await add(app_db, code(used_at=NOW))  # used codes don't count
    await add(app_db, code())
    with pytest.raises(IntegrityError, match="uq_claim_codes_one_open_per_connection"):
        await add(app_db, code())


async def test_a_claim_code_must_expire_after_it_was_issued(app_db: Database) -> None:
    number = connection()
    await add(app_db, number)
    with pytest.raises(IntegrityError, match="expires_after_creation"):
        await add(
            app_db,
            ClaimCode(
                connection_id=number.id, code_hash="hash", expires_at=NOW - timedelta(hours=1)
            ),
        )


async def test_one_template_per_purpose_and_language_in_a_business_account(
    app_db: Database,
) -> None:
    waba = f"waba-{uuid.uuid4().hex}"

    def template(name: str, language: str = "ar") -> WhatsAppTemplate:
        return WhatsAppTemplate(
            waba_id=waba,
            purpose="order_shipped",
            name=name,
            language=language,
            body="تم شحن طلبك رقم {{1}} من متجر {{2}}.",
        )

    await add(app_db, template("order_shipped_v1"), template("order_shipped_en", "en"))
    with pytest.raises(IntegrityError, match="uq_whatsapp_templates_waba_id_purpose_language"):
        await add(app_db, template("order_shipped_v2"))


async def test_template_purposes_are_checked(app_db: Database) -> None:
    with pytest.raises(IntegrityError, match="purpose_valid"):
        await add(
            app_db,
            WhatsAppTemplate(
                waba_id="waba", purpose="promotion", name="sale", language="ar", body="..."
            ),
        )


async def test_incoming_messages_have_no_delivery_status(
    app_db: Database, owner_db: Database
) -> None:
    store = await seed_store(owner_db)  # its message is an incoming one
    with pytest.raises(IntegrityError, match="delivery_status_outbound_only"):
        async with app_db.store_transaction(store.store_id) as s:
            await s.execute(
                update(Message).where(Message.id == store.message_id).values(delivery_status="read")
            )
