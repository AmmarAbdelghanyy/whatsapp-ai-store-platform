"""Helpers for calling the API in tests."""

import uuid
from dataclasses import dataclass
from typing import Any

from httpx import AsyncClient, Response

PASSWORD = "correct horse battery staple"


@dataclass(frozen=True)
class Owner:
    id: uuid.UUID
    email: str
    access_token: str
    refresh_token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}


def unique_email(prefix: str = "owner") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def assert_status(response: Response, expected: int) -> Any:
    assert response.status_code == expected, response.text
    return response.json() if response.content else None


async def register(client: AsyncClient, email: str | None = None, **fields: str) -> Owner:
    payload = {"email": email or unique_email(), "password": PASSWORD, "full_name": "Mona Ali"}
    payload.update(fields)
    response = await client.post("/api/v1/auth/register", json=payload)
    body = assert_status(response, 201)
    return Owner(
        id=uuid.UUID(body["user"]["id"]),
        email=body["user"]["email"],
        access_token=body["access_token"],
        refresh_token=response.cookies["refresh_token"],
    )


async def create_store(client: AsyncClient, owner: Owner, **fields: Any) -> dict[str, Any]:
    payload = {"name": "Mona's Closet", "currency": "EGP", "timezone": "Africa/Cairo"}
    payload.update(fields)
    response = await client.post("/api/v1/stores", json=payload, headers=owner.headers)
    return assert_status(response, 201)


async def register_with_store(client: AsyncClient, name: str = "Mona's Closet") -> Owner:
    owner = await register(client)
    await create_store(client, owner, name=name)
    return owner


async def post_with_refresh_cookie(client: AsyncClient, path: str, token: str) -> Response:
    """Sends exactly this refresh token, ignoring whatever cookie the client stored."""
    client.cookies.clear()
    return await client.post(path, headers={"Cookie": f"refresh_token={token}"})


def product_payload(**overrides: Any) -> dict[str, Any]:
    """A hoodie in two sizes, 5 and 2 in stock."""
    payload: dict[str, Any] = {
        "name": "Oversized hoodie",
        "description": "Heavy cotton hoodie",
        "category": "Hoodies",
        "attributes": {"material": "cotton", "fit": "oversized"},
        "base_price": "450.00",
        "variants": [
            {"sku": f"HD-M-{uuid.uuid4().hex[:6]}", "options": {"size": "M"}, "stock_quantity": 5},
            {"sku": f"HD-L-{uuid.uuid4().hex[:6]}", "options": {"size": "L"}, "stock_quantity": 2},
        ],
    }
    payload.update(overrides)
    return payload


async def create_product(client: AsyncClient, owner: Owner, **overrides: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/products", json=product_payload(**overrides), headers=owner.headers
    )
    return assert_status(response, 201)
