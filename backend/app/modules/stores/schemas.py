import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.core.fields import InputModel, Money, PatchModel, text
from app.modules.stores.models import Store
from app.modules.stores.subscriptions import SubscriptionState, SubscriptionStatus


def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone. Use a name like 'Africa/Cairo'.") from exc
    return value


# ISO 4217 code such as EGP, SAR or USD.
Currency = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")
]
TimeZone = Annotated[str, text(64, 1), AfterValidator(_valid_timezone)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ()-]{6,24}$")]
StoreName = Annotated[str, text(100, 1)]
BusinessType = Annotated[str, text(50, 1)]
Description = Annotated[str, text(2000)]
Address = Annotated[str, text(500)]

# --- Working hours -----------------------------------------------------------------
# {"sun": [["10:00", "14:00"], ["16:00", "23:00"]], "fri": []}. A missing day, or an empty
# list, means closed. Times are in the store's time zone. "24:00" closes at midnight.

Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TimeOfDay = Annotated[str, StringConstraints(pattern=r"^(([01]\d|2[0-3]):[0-5]\d|24:00)$")]
OpeningSlot = tuple[TimeOfDay, TimeOfDay]


def _valid_slots(slots: list[OpeningSlot]) -> list[OpeningSlot]:
    ordered = sorted(slots)
    for opens, closes in ordered:
        if opens >= closes:
            raise ValueError(f"Opening time {opens} must be before closing time {closes}.")
    for (_, first_closes), (second_opens, _) in zip(ordered, ordered[1:], strict=False):
        if second_opens < first_closes:
            raise ValueError("Opening times on the same day must not overlap.")
    return ordered


DaySlots = Annotated[list[OpeningSlot], Field(max_length=4), AfterValidator(_valid_slots)]
WorkingHours = dict[Day, DaySlots]


class StoreCreate(InputModel):
    name: StoreName
    currency: Currency
    timezone: TimeZone = "UTC"
    business_type: BusinessType = "clothing"
    description: Description | None = None
    contact_phone: Phone | None = None
    contact_email: EmailStr | None = None
    address: Address | None = None


class StoreUpdate(PatchModel):
    """Store settings (SRS 3.1). Send only the fields to change."""

    not_nullable = frozenset(
        {
            "name",
            "currency",
            "timezone",
            "business_type",
            "working_hours",
            "agent_enabled",
            "low_stock_threshold",
        }
    )

    name: StoreName | None = None
    currency: Currency | None = None
    timezone: TimeZone | None = None
    business_type: BusinessType | None = None
    description: Description | None = None
    contact_phone: Phone | None = None
    contact_email: EmailStr | None = None
    address: Address | None = None
    working_hours: WorkingHours | None = None
    agent_enabled: bool | None = Field(
        default=None,
        description="Turns the AI agent on or off. Switching it on needs a connected "
        "WhatsApp number. The agent answers only while the subscription is active.",
    )
    default_shipping_fee: Money | None = Field(
        default=None,
        description="Fee for governorates without a shipping zone. Null: no delivery there.",
    )
    free_shipping_threshold: Money | None = Field(
        default=None,
        description="Orders with at least this subtotal ship free. Null: never free.",
    )
    low_stock_threshold: Annotated[int, Field(ge=0, le=100_000)] | None = None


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
    working_hours: dict[str, list[list[str]]]
    agent_enabled: bool
    default_shipping_fee: Decimal | None
    free_shipping_threshold: Decimal | None
    low_stock_threshold: int
    created_at: datetime
    updated_at: datetime
    subscription: SubscriptionOut

    @classmethod
    def build(cls, store: Store, status: SubscriptionStatus) -> "StoreOut":
        fields = {name: getattr(store, name) for name in cls.model_fields if name != "subscription"}
        return cls(**fields, subscription=SubscriptionOut.from_status(status))
