"""Input rules for sign-up and store creation."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.identity.schemas import LoginRequest, RegisterRequest
from app.modules.stores.schemas import StoreCreate


def test_emails_are_normalised_to_lowercase() -> None:
    body = RegisterRequest(email="  Mona@Example.COM ", password="12345678", full_name=" Mona ")
    assert body.email == "mona@example.com"
    assert body.full_name == "Mona"
    assert LoginRequest(email="MONA@example.com", password="x").email == "mona@example.com"


@pytest.mark.parametrize(
    "fields",
    [
        {"email": "not-an-email"},
        {"password": "short"},
        {"password": "x" * 129},
        {"full_name": "   "},
    ],
)
def test_invalid_registration_is_rejected(fields: dict) -> None:
    data = {"email": "mona@example.com", "password": "12345678", "full_name": "Mona"} | fields
    with pytest.raises(ValidationError):
        RegisterRequest(**data)


def test_store_defaults_and_normalisation() -> None:
    store = StoreCreate(name="  Mona's Closet ", currency="egp")
    assert store.name == "Mona's Closet"
    assert store.currency == "EGP"
    assert store.timezone == "UTC"
    assert store.business_type == "clothing"
    assert store.shipping_fee == Decimal("0")


@pytest.mark.parametrize(
    "fields",
    [
        {"name": ""},
        {"currency": "EURO"},
        {"currency": "E1"},
        {"timezone": "Mars/Olympus"},
        {"timezone": "../../etc/passwd"},
        {"shipping_fee": "-1"},
        {"shipping_fee": "1.234"},
        {"contact_phone": "call me"},
        {"contact_email": "nope"},
    ],
)
def test_invalid_store_is_rejected(fields: dict) -> None:
    with pytest.raises(ValidationError):
        StoreCreate(**({"name": "Shop", "currency": "EGP"} | fields))
