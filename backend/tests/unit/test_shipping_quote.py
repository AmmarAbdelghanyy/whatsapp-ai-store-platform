"""The shipping fee rules (SRS 4.6.5)."""

from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.core.governorates import Governorate
from app.modules.shipping.quote import FeeSource, quote_shipping


@dataclass
class Zone:
    fee: Decimal
    delivery_days_min: int | None = None
    delivery_days_max: int | None = None


CAIRO = Zone(Decimal("50.00"), 1, 2)


def test_the_zone_fee_comes_first() -> None:
    quote = quote_shipping(
        Governorate.CAIRO,
        zone=CAIRO,
        default_fee=Decimal("90.00"),
        free_shipping_threshold=None,
        subtotal=Decimal("400.00"),
    )
    assert quote.delivers
    assert quote.source is FeeSource.ZONE
    assert quote.fee == quote.standard_fee == Decimal("50.00")
    assert (quote.delivery_days_min, quote.delivery_days_max) == (1, 2)
    assert quote.total == Decimal("450.00")
    assert not quote.free_shipping


def test_governorates_without_a_zone_use_the_default_fee() -> None:
    quote = quote_shipping(
        Governorate.ASWAN, zone=None, default_fee=Decimal("90.00"), free_shipping_threshold=None
    )
    assert quote.delivers
    assert quote.source is FeeSource.DEFAULT
    assert quote.fee == Decimal("90.00")
    assert (quote.delivery_days_min, quote.delivery_days_max) == (None, None)
    assert quote.subtotal is None
    assert quote.total is None


def test_no_zone_and_no_default_fee_means_no_delivery() -> None:
    quote = quote_shipping(
        Governorate.ASWAN,
        zone=None,
        default_fee=None,
        free_shipping_threshold=Decimal("1000.00"),
        subtotal=Decimal("5000.00"),
    )
    assert not quote.delivers
    assert quote.source is None
    assert quote.fee is None
    assert quote.total is None
    assert not quote.free_shipping  # free shipping never makes an undeliverable area deliverable


@pytest.mark.parametrize(
    ("subtotal", "free", "fee", "total"),
    [
        ("999.99", False, "50.00", "1049.99"),
        ("1000.00", True, "0.00", "1000.00"),  # reaching the threshold is enough
        ("1500.00", True, "0.00", "1500.00"),
    ],
)
def test_free_shipping_from_the_threshold(subtotal: str, free: bool, fee: str, total: str) -> None:
    quote = quote_shipping(
        Governorate.CAIRO,
        zone=CAIRO,
        default_fee=None,
        free_shipping_threshold=Decimal("1000.00"),
        subtotal=Decimal(subtotal),
    )
    assert quote.free_shipping is free
    assert quote.fee == Decimal(fee)
    assert quote.standard_fee == Decimal("50.00")
    assert quote.total == Decimal(total)


def test_free_shipping_also_applies_to_the_default_fee() -> None:
    quote = quote_shipping(
        Governorate.ASWAN,
        zone=None,
        default_fee=Decimal("90.00"),
        free_shipping_threshold=Decimal("500.00"),
        subtotal=Decimal("500.00"),
    )
    assert quote.free_shipping
    assert (quote.fee, quote.total) == (Decimal("0.00"), Decimal("500.00"))


def test_without_a_subtotal_the_standard_fee_is_quoted_with_the_threshold() -> None:
    quote = quote_shipping(
        Governorate.CAIRO,
        zone=CAIRO,
        default_fee=None,
        free_shipping_threshold=Decimal("1000.00"),
    )
    assert not quote.free_shipping
    assert quote.fee == Decimal("50.00")
    assert quote.free_shipping_threshold == Decimal("1000.00")


def test_a_free_zone() -> None:
    quote = quote_shipping(
        Governorate.GIZA,
        zone=Zone(Decimal("0.00")),
        default_fee=None,
        free_shipping_threshold=None,
        subtotal=Decimal("100.00"),
    )
    assert quote.delivers
    assert quote.fee == Decimal("0.00")
    assert not quote.free_shipping  # free because of the zone, not the threshold
