import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.modules.stores.models import Store
from app.modules.stores.subscriptions import SubscriptionState, SubscriptionStatus


def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone. Use a name like 'Africa/Cairo'.") from exc
    return value


def _text(max_length: int, min_length: int = 0) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


# ISO 4217 code such as EGP, SAR or USD.
Currency = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")
]
TimeZone = Annotated[str, _text(64, 1), AfterValidator(_valid_timezone)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ()-]{6,24}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class StoreCreate(BaseModel):
    name: Annotated[str, _text(100, 1)]
    currency: Currency
    timezone: TimeZone = "UTC"
    business_type: Annotated[str, _text(50, 1)] = "clothing"
    description: Annotated[str, _text(2000)] | None = None
    contact_phone: Phone | None = None
    contact_email: EmailStr | None = None
    address: Annotated[str, _text(500)] | None = None
    shipping_fee: Money = Decimal("0")


class SubscriptionOut(BaseModel):
    state: SubscriptionState
    plan: str | None
    ends_at: datetime | None
    grace_ends_at: datetime | None
    agent_allowed: bool = Field(description="Whether the AI agent may answer customers.")

    @classmethod
    def from_status(cls, status: SubscriptionStatus) -> "SubscriptionOut":
        return cls(
            state=status.state,
            plan=status.plan,
            ends_at=status.ends_at,
            grace_ends_at=status.grace_ends_at,
            agent_allowed=status.agent_allowed,
        )


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    business_type: str
    description: str | None
    contact_phone: str | None
    contact_email: str | None
    address: str | None
    currency: str
    timezone: str
    agent_enabled: bool
    shipping_fee: Decimal
    low_stock_threshold: int
    created_at: datetime
    subscription: SubscriptionOut

    @classmethod
    def build(cls, store: Store, status: SubscriptionStatus) -> "StoreOut":
        fields = {name: getattr(store, name) for name in cls.model_fields if name != "subscription"}
        return cls(**fields, subscription=SubscriptionOut.from_status(status))
