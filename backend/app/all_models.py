"""Imports every model so `Base.metadata` knows all tables (used by Alembic and tests)."""

from app.agent.models import PendingAction
from app.channels.whatsapp.models import ClaimCode, WhatsAppConnection, WhatsAppTemplate
from app.core.orm import Base
from app.modules.audit.models import AuditLog
from app.modules.catalog.models import InventoryMovement, Product, ProductVariant
from app.modules.conversations.models import Conversation, Handoff, Message
from app.modules.customers.models import Customer, CustomerAddress
from app.modules.identity.models import AuthSession, User
from app.modules.knowledge.models import KnowledgeChunk, KnowledgeDocument
from app.modules.notifications.models import Notification
from app.modules.orders.models import Order, OrderItem
from app.modules.shipping.models import ShippingZone
from app.modules.stores.models import Store, Subscription

__all__ = [
    "AuditLog",
    "AuthSession",
    "Base",
    "ClaimCode",
    "Conversation",
    "Customer",
    "CustomerAddress",
    "Handoff",
    "InventoryMovement",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "Message",
    "Notification",
    "Order",
    "OrderItem",
    "PendingAction",
    "Product",
    "ProductVariant",
    "ShippingZone",
    "Store",
    "Subscription",
    "User",
    "WhatsAppConnection",
    "WhatsAppTemplate",
]
