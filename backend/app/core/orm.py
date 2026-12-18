"""SQLAlchemy base class, shared columns and helpers for store-scoped tables."""

import uuid
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Predictable constraint and index names, so migrations stay readable and reviewable.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Marks a table as holding one store's data. Such tables get row-level security.
TENANT_INFO_KEY = "tenant_scoped"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        str: Text(),
        datetime: DateTime(timezone=True),
        # Money: exact decimals, never floats.
        Decimal: Numeric(12, 2),
        dict[str, Any]: JSONB(),
    }


# sort_order puts id and store_id first and the timestamps last in every table.


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
        sort_order=-100,
    )


class CreatedAt:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), sort_order=100)


class Timestamps(CreatedAt):
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), sort_order=101
    )


class StoreScoped:
    """Adds `store_id`. Use with `tenant_table_args()` so the table also gets RLS."""

    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), index=True, sort_order=-90
    )


def tenant_table_args(*items: Any, referenced: bool = False) -> tuple[Any, ...]:
    """`__table_args__` for a store-scoped table.

    referenced=True adds a unique (store_id, id) pair, which other tables need in order to
    point at this one with `same_store_fk()`.
    """
    extra: list[Any] = [UniqueConstraint("store_id", "id")] if referenced else []
    return (*items, *extra, {"info": {TENANT_INFO_KEY: True}})


def same_store_fk(
    column: str, target_table: str, ondelete: str | None = None
) -> ForeignKeyConstraint:
    """A foreign key that also matches store_id.

    It makes it impossible for a row in one store to point at a row of another store,
    even if application code passes the wrong id.
    """
    return ForeignKeyConstraint(
        ["store_id", column],
        [f"{target_table}.store_id", f"{target_table}.id"],
        ondelete=ondelete,
    )


def check_in(column: str, values: Iterable[str], name: str) -> CheckConstraint:
    """CHECK that a text column holds one of the allowed values."""
    allowed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


class ActorType(StrEnum):
    """Who performed an action, for audit logs and stock history."""

    OWNER = "owner"
    AGENT = "agent"
    CUSTOMER = "customer"
    # A platform team member using the operator commands (SRS 3.3).
    OPERATOR = "operator"
    SYSTEM = "system"
