"""Input rules for products, variants, stock changes and store settings."""

import pytest
from pydantic import ValidationError

from app.modules.audit.service import describe_changes
from app.modules.catalog.schemas import (
    ProductCreate,
    ProductUpdate,
    StockChange,
    VariantCreate,
    VariantUpdate,
)
from app.modules.stores.schemas import StoreUpdate


def product(**overrides: object) -> dict:
    return {"name": "Hoodie", "base_price": "450", "variants": [{"options": {"size": "M"}}]} | (
        overrides
    )


def test_option_names_are_normalised() -> None:
    variant = VariantCreate(options={" Size ": " M ", "COLOR": "Black"})
    assert variant.options == {"size": "M", "color": "Black"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"variants": []},  # a product needs at least one variant
        {"variants": [{"options": {"size": "M"}}, {"options": {"Size": "M"}}]},  # same options
        {"variants": [{"sku": "A1", "options": {"size": "M"}}, {"sku": "A1"}]},  # same SKU
        {"base_price": "-1"},
        {"base_price": "10.999"},
        {"name": "  "},
        {"variants": [{"stock_quantity": -1}]},
        {"variants": [{"sku": "has space"}]},
        {"variants": [{"options": {f"k{i}": "v" for i in range(6)}}]},  # too many options
        {"colour": "red"},  # unknown field
    ],
)
def test_invalid_products_are_rejected(overrides: dict) -> None:
    with pytest.raises(ValidationError):
        ProductCreate(**product(**overrides))


def test_patch_only_reports_fields_that_were_sent() -> None:
    assert ProductUpdate(category=None).changes() == {"category": None}  # clears it
    assert ProductUpdate().changes() == {}


@pytest.mark.parametrize(
    ("model", "body"),
    [
        (ProductUpdate, {"name": None}),
        (ProductUpdate, {"base_price": None}),
        (VariantUpdate, {"options": None}),
        (StoreUpdate, {"currency": None}),
        (StoreUpdate, {"agent_enabled": None}),
    ],
)
def test_required_fields_cannot_be_cleared(model: type, body: dict) -> None:
    with pytest.raises(ValidationError, match="can't be null"):
        model(**body)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"delta": 10}, "restock"),
        ({"delta": -2}, "adjustment"),
        ({"delta": 3, "reason": "adjustment"}, "adjustment"),
        ({"set_to": 0}, "adjustment"),
    ],
)
def test_stock_change_reason(body: dict, reason: str) -> None:
    assert StockChange(**body).movement_reason() == reason


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"delta": 1, "set_to": 1},
        {"delta": 0},
        {"set_to": -1},
        {"delta": -1, "reason": "restock"},
    ],
)
def test_invalid_stock_changes_are_rejected(body: dict) -> None:
    with pytest.raises(ValidationError):
        StockChange(**body)


def test_working_hours_are_sorted_and_checked() -> None:
    hours = StoreUpdate(working_hours={"sun": [["16:00", "23:00"], ["10:00", "14:00"]], "fri": []})
    assert hours.working_hours == {"sun": [("10:00", "14:00"), ("16:00", "23:00")], "fri": []}
    assert StoreUpdate(working_hours={"sat": [["18:00", "24:00"]]}).working_hours


@pytest.mark.parametrize(
    "hours",
    [
        {"sun": [["14:00", "10:00"]]},  # closes before it opens
        {"sun": [["10:00", "15:00"], ["14:00", "18:00"]]},  # overlap
        {"sun": [["9:00", "17:00"]]},  # not HH:MM
        {"sun": [["10:00", "25:00"]]},
        {"someday": [["10:00", "12:00"]]},
    ],
)
def test_invalid_working_hours_are_rejected(hours: dict) -> None:
    with pytest.raises(ValidationError):
        StoreUpdate(working_hours=hours)


def test_audit_changes_ignore_equal_values_in_other_forms() -> None:
    from decimal import Decimal

    before = {"fee": Decimal("5.50"), "hours": [["10:00", "14:00"]], "name": "Old"}
    after = {"fee": Decimal("5.5"), "hours": [("10:00", "14:00")], "name": "New"}
    assert describe_changes(before, after) == {"name": {"from": "Old", "to": "New"}}
