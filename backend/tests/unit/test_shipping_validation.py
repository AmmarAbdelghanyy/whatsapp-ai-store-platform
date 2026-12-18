"""Input rules for shipping zones (SRS 4.6.5)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.governorates import GOVERNORATE_NAMES, Governorate
from app.modules.shipping.schemas import GovernorateOut, ZoneCreate, ZoneUpdate


def test_every_governorate_has_both_names() -> None:
    assert len(Governorate) == 27
    assert set(GOVERNORATE_NAMES) == set(Governorate)
    assert GovernorateOut.of(Governorate.KAFR_EL_SHEIKH).model_dump() == {
        "code": "kafr_el_sheikh",
        "name_ar": "كفر الشيخ",
        "name_en": "Kafr El Sheikh",
    }


def test_a_zone_without_delivery_days() -> None:
    zone = ZoneCreate(governorate="giza", fee="40")
    assert zone.governorate is Governorate.GIZA
    assert zone.fee == Decimal("40")
    assert (zone.delivery_days_min, zone.delivery_days_max) == (None, None)


@pytest.mark.parametrize(
    "fields",
    [
        {"governorate": "Giza"},
        {"governorate": "الجيزة"},
        {"fee": "-0.01"},
        {"fee": "10.001"},
        {"delivery_days_min": 1},
        {"delivery_days_max": 3},
        {"delivery_days_min": 5, "delivery_days_max": 2},
        {"delivery_days_min": 1, "delivery_days_max": 61},
        {"delivery_days_min": -1, "delivery_days_max": 2},
        {"note": "extra fields are refused"},
    ],
)
def test_invalid_zones_are_rejected(fields: dict) -> None:
    with pytest.raises(ValidationError):
        ZoneCreate(**({"governorate": "giza", "fee": "40"} | fields))


def test_a_zone_change_sends_only_what_changed() -> None:
    assert ZoneUpdate(fee="30").changes() == {"fee": Decimal("30")}
    cleared = ZoneUpdate(delivery_days_min=None, delivery_days_max=None)
    assert cleared.changes() == {"delivery_days_min": None, "delivery_days_max": None}


@pytest.mark.parametrize(
    "fields",
    [
        {"fee": None},
        {"delivery_days_min": 2},
        {"delivery_days_max": None},
        {"delivery_days_min": 3, "delivery_days_max": 1},
        {"governorate": "cairo"},
    ],
)
def test_invalid_zone_changes_are_rejected(fields: dict) -> None:
    with pytest.raises(ValidationError):
        ZoneUpdate(**fields)
