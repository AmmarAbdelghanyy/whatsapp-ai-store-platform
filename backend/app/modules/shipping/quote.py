"""How the shipping fee is worked out (SRS 4.6.5). Pure logic with no database access.

1. The store's zone for the delivery governorate, if there is one.
2. Otherwise the store's default fee, if it has one.
3. Otherwise the store doesn't deliver there: no order can be prepared, and the agent
   offers a human instead.

The fee is zero when the subtotal reaches the store's free-shipping threshold. The agent
quotes only these figures; the language model never does the arithmetic.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from app.core.governorates import Governorate

ZERO = Decimal("0.00")


class FeeSource(StrEnum):
    ZONE = "zone"  # the store's zone for this governorate
    DEFAULT = "default"  # the store's fee for governorates without a zone


class ZoneTerms(Protocol):
    @property
    def fee(self) -> Decimal: ...
    @property
    def delivery_days_min(self) -> int | None: ...
    @property
    def delivery_days_max(self) -> int | None: ...


@dataclass(frozen=True)
class ShippingQuote:
    governorate: Governorate
    delivers: bool
    source: FeeSource | None
    # What the customer pays, or None when the store doesn't deliver there.
    fee: Decimal | None
    # The zone or default fee before the free-shipping rule.
    standard_fee: Decimal | None
    free_shipping: bool
    free_shipping_threshold: Decimal | None
    delivery_days_min: int | None
    delivery_days_max: int | None
    subtotal: Decimal | None
    # subtotal + fee, when a subtotal was given and the store delivers there.
    total: Decimal | None


def quote_shipping(
    governorate: Governorate,
    *,
    zone: ZoneTerms | None,
    default_fee: Decimal | None,
    free_shipping_threshold: Decimal | None,
    subtotal: Decimal | None = None,
) -> ShippingQuote:
    """The shipping fee for one delivery. Without a subtotal, free shipping can't be
    decided, so the standard fee is quoted along with the threshold."""
    if zone is not None:
        source, standard = FeeSource.ZONE, zone.fee
        days = (zone.delivery_days_min, zone.delivery_days_max)
    elif default_fee is not None:
        source, standard, days = FeeSource.DEFAULT, default_fee, (None, None)
    else:
        return ShippingQuote(
            governorate=governorate,
            delivers=False,
            source=None,
            fee=None,
            standard_fee=None,
            free_shipping=False,
            free_shipping_threshold=free_shipping_threshold,
            delivery_days_min=None,
            delivery_days_max=None,
            subtotal=subtotal,
            total=None,
        )

    free = (
        subtotal is not None
        and free_shipping_threshold is not None
        and subtotal >= free_shipping_threshold
    )
    fee = ZERO if free else standard
    return ShippingQuote(
        governorate=governorate,
        delivers=True,
        source=source,
        fee=fee,
        standard_fee=standard,
        free_shipping=free,
        free_shipping_threshold=free_shipping_threshold,
        delivery_days_min=days[0],
        delivery_days_max=days[1],
        subtotal=subtotal,
        total=None if subtotal is None else subtotal + fee,
    )
