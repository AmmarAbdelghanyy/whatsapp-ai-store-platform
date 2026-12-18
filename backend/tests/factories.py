"""Test data: a complete small store with one of everything."""

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.all_models import (
    AuditLog,
    Conversation,
    Customer,
    CustomerAddress,
    Handoff,
    InventoryMovement,
    KnowledgeChunk,
    KnowledgeDocument,
    Message,
    Notification,
    Order,
    OrderItem,
    PendingAction,
    Product,
    ProductVariant,
    ShippingZone,
    Store,
    User,
    WhatsAppConnection,
)
from app.core.db import Database


@dataclass(frozen=True)
class SeededStore:
    store_id: uuid.UUID
    owner_id: uuid.UUID
    product_id: uuid.UUID
    variant_id: uuid.UUID
    customer_id: uuid.UUID
    wa_phone: str
    conversation_id: uuid.UUID
    order_id: uuid.UUID
    message_id: uuid.UUID


# The delivery details an order copies at order time.
TEST_ADDRESS = {
    "recipient_name": "Sara",
    "phone": "201001234567",
    "governorate": "cairo",
    "area": "Maadi",
    "address_line": "1 Test St",
}


def random_phone() -> str:
    return "20" + "".join(random.choices("0123456789", k=10))


async def seed_store(
    db: Database, name: str = "Test store", wa_phone: str | None = None
) -> SeededStore:
    """Creates a store with at least one row in every store-scoped table."""
    ids = {
        k: uuid.uuid4()
        for k in (
            "owner",
            "store",
            "product",
            "variant",
            "customer",
            "conversation",
            "order",
            "message",
            "document",
        )
    }
    phone = wa_phone or random_phone()
    async with db.system_transaction() as s:
        s.add(
            User(
                id=ids["owner"],
                email=f"owner-{ids['owner'].hex}@example.com",
                password_hash="not-a-real-hash",
                full_name="Test Owner",
            )
        )
        await s.flush()
        s.add(Store(id=ids["store"], owner_id=ids["owner"], name=name, currency="USD"))
        await s.flush()
        sid = ids["store"]
        s.add(
            Product(
                id=ids["product"], store_id=sid, name="Black hoodie", base_price=Decimal("450.00")
            )
        )
        s.add(Customer(id=ids["customer"], store_id=sid, wa_phone=phone, name="Sara"))
        await s.flush()
        s.add(
            ProductVariant(
                id=ids["variant"],
                store_id=sid,
                product_id=ids["product"],
                options={"size": "M", "color": "black"},
                stock_quantity=5,
            )
        )
        s.add(
            Conversation(
                id=ids["conversation"],
                store_id=sid,
                customer_id=ids["customer"],
                channel="whatsapp",
            )
        )
        await s.flush()
        s.add(
            Message(
                id=ids["message"],
                store_id=sid,
                conversation_id=ids["conversation"],
                direction="inbound",
                sender_type="customer",
                body="Hi",
                channel_message_id=f"wamid.{uuid.uuid4().hex}",
            )
        )
        s.add(
            Order(
                id=ids["order"],
                store_id=sid,
                customer_id=ids["customer"],
                order_number=1,
                source="agent",
                currency="USD",
                subtotal=Decimal("450.00"),
                shipping_fee=Decimal("0"),
                total=Decimal("450.00"),
                delivery_governorate="cairo",
                delivery_address=TEST_ADDRESS,
                conversation_id=ids["conversation"],
            )
        )
        await s.flush()
        s.add(
            OrderItem(
                store_id=sid,
                order_id=ids["order"],
                variant_id=ids["variant"],
                product_name="Black hoodie",
                variant_options={"size": "M"},
                unit_price=Decimal("450.00"),
                quantity=1,
                line_total=Decimal("450.00"),
            )
        )
        s.add(
            Handoff(
                store_id=sid,
                conversation_id=ids["conversation"],
                reason="customer_request",
                status="resolved",
                resolved_at=datetime.now(UTC),
            )
        )
        s.add(
            PendingAction(
                store_id=sid,
                conversation_id=ids["conversation"],
                action_type="create_order",
                payload={},
                summary="1 x Black hoodie",
                status="confirmed",
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )
        s.add(
            KnowledgeDocument(
                id=ids["document"],
                store_id=sid,
                kind="return_policy",
                title="Returns",
                content="Returns accepted within 14 days.",
            )
        )
        s.add(Notification(store_id=sid, type="new_order", title="New order 1"))
        s.add(
            ShippingZone(
                store_id=sid,
                governorate="cairo",
                fee=Decimal("50.00"),
                delivery_days_min=1,
                delivery_days_max=2,
            )
        )
        s.add(
            CustomerAddress(
                store_id=sid,
                customer_id=ids["customer"],
                governorate="cairo",
                area="Maadi",
                address_line="1 Test St",
                is_default=True,
            )
        )
        s.add(
            InventoryMovement(
                store_id=sid,
                variant_id=ids["variant"],
                order_id=ids["order"],
                delta=-1,
                reason="order_placed",
                actor_type="agent",
            )
        )
        s.add(
            AuditLog(
                store_id=sid,
                actor_type="agent",
                action="order.created",
                entity_type="order",
                entity_id=ids["order"],
            )
        )
        await s.flush()
        s.add(
            KnowledgeChunk(
                store_id=sid,
                document_id=ids["document"],
                chunk_index=0,
                content="Returns accepted within 14 days.",
                embedding=[0.0] * 1023 + [1.0],
            )
        )

    return SeededStore(
        store_id=ids["store"],
        owner_id=ids["owner"],
        product_id=ids["product"],
        variant_id=ids["variant"],
        customer_id=ids["customer"],
        wa_phone=phone,
        conversation_id=ids["conversation"],
        order_id=ids["order"],
        message_id=ids["message"],
    )


async def add_order_for_variant(db: Database, store_id: uuid.UUID, variant_id: uuid.UUID) -> None:
    """Puts one unit of a variant in a new order, as an order placed by a customer would."""
    customer_id, order_id = uuid.uuid4(), uuid.uuid4()
    async with db.store_transaction(store_id) as s:
        s.add(Customer(id=customer_id, store_id=store_id, wa_phone=random_phone()))
        await s.flush()
        number = random.randint(1000, 10**9)
        s.add(
            Order(
                id=order_id,
                store_id=store_id,
                customer_id=customer_id,
                order_number=number,
                source="agent",
                currency="EGP",
                subtotal=Decimal("100.00"),
                shipping_fee=Decimal("0"),
                total=Decimal("100.00"),
                delivery_address=TEST_ADDRESS,
                delivery_governorate="cairo",
            )
        )
        await s.flush()
        s.add(
            OrderItem(
                store_id=store_id,
                order_id=order_id,
                variant_id=variant_id,
                product_name="Ordered product",
                variant_options={},
                unit_price=Decimal("100.00"),
                quantity=1,
                line_total=Decimal("100.00"),
            )
        )


async def connect_whatsapp(
    db: Database, store_id: uuid.UUID, *, status: str = "connected"
) -> WhatsAppConnection:
    """Gives a store a WhatsApp number, as claiming one with a code will (SRS 4.1)."""
    now = datetime.now(UTC)
    connection = WhatsAppConnection(
        store_id=store_id,
        phone_number=random_phone(),
        phone_number_id=f"pnid-{uuid.uuid4().hex}",
        waba_id="waba-test",
        access_token_encrypted="encrypted-token",
        connection_method="claim_code",
        status=status,
        connected_at=now,
        disconnected_at=now if status == "disconnected" else None,
    )
    async with db.system_transaction() as s:
        s.add(connection)
    return connection
