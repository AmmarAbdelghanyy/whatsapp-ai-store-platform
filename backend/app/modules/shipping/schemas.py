import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, Field, model_validator

from app.core.fields import InputModel, Money, PatchModel
from app.core.governorates import GOVERNORATE_NAMES, Governorate
from app.modules.shipping.models import ShippingZone
from app.modules.shipping.quote import FeeSource, ShippingQuote

DeliveryDays = Annotated[int, Field(ge=0, le=60)]


def _check_days(low: int | None, high: int | None) -> None:
    if (low is None) != (high is None):
        raise ValueError("Give both delivery_days_min and delivery_days_max, or neither.")
    if low is not None and high is not None and low > high:
        raise ValueError("delivery_days_min can't be more than delivery_days_max.")


class GovernorateOut(BaseModel):
    code: Governorate
    name_ar: str
    name_en: str

    @classmethod
    def of(cls, governorate: Governorate) -> "GovernorateOut":
        names = GOVERNORATE_NAMES[governorate]
        return cls(code=governorate, name_ar=names.arabic, name_en=names.english)


class ZoneCreate(InputModel):
    governorate: Governorate
    fee: Money
    delivery_days_min: DeliveryDays | None = None
    delivery_days_max: DeliveryDays | None = None

    @model_validator(mode="after")
    def _days(self) -> "ZoneCreate":
        _check_days(self.delivery_days_min, self.delivery_days_max)
        return self


class ZoneUpdate(PatchModel):
    """Send only the fields to change. To move a zone to another governorate, delete it and
    add a new one. The delivery days are changed together: send both, or both as null."""

    not_nullable = frozenset({"fee"})

    fee: Money | None = None
    delivery_days_min: DeliveryDays | None = None
    delivery_days_max: DeliveryDays | None = None

    @model_validator(mode="after")
    def _days(self) -> "ZoneUpdate":
        sent = {"delivery_days_min", "delivery_days_max"} & self.model_fields_set
        if len(sent) == 1:
            raise ValueError("Change delivery_days_min and delivery_days_max together.")
        _check_days(self.delivery_days_min, self.delivery_days_max)
        return self


class ZoneOut(BaseModel):
    id: uuid.UUID
    governorate: GovernorateOut
    fee: Decimal
    delivery_days_min: int | None
    delivery_days_max: int | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, zone: ShippingZone) -> "ZoneOut":
        return cls(
            id=zone.id,
            governorate=GovernorateOut.of(Governorate(zone.governorate)),
            fee=zone.fee,
            delivery_days_min=zone.delivery_days_min,
            delivery_days_max=zone.delivery_days_max,
            created_at=zone.created_at,
            updated_at=zone.updated_at,
        )


class QuoteOut(BaseModel):
    governorate: GovernorateOut
    delivers: bool = Field(description="False when there is no zone and no default fee.")
    source: FeeSource | None
    fee: Decimal | None = Field(description="What the customer pays for shipping.")
    standard_fee: Decimal | None = Field(description="The fee before free shipping.")
    free_shipping: bool
    free_shipping_threshold: Decimal | None
    delivery_days_min: int | None
    delivery_days_max: int | None
    subtotal: Decimal | None
    total: Decimal | None = Field(description="Subtotal plus shipping, if a subtotal was given.")

    @classmethod
    def build(cls, quote: ShippingQuote) -> "QuoteOut":
        fields: dict[str, Any] = {
            name: getattr(quote, name) for name in cls.model_fields if name != "governorate"
        }
        return cls(**fields, governorate=GovernorateOut.of(quote.governorate))
