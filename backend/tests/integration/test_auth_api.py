"""Owner sign-up, login, token refresh and logout through the real API (SRS 4.1, 7.2)."""

import asyncio
import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from app.core import security
from app.core.db import Database
from app.modules.identity.models import AuthSession, User
from tests.api import (
    PASSWORD,
    assert_status,
    post_with_refresh_cookie,
    register,
    unique_email,
)

pytestmark = pytest.mark.integration


async def login(client: AsyncClient, email: str, password: str = PASSWORD) -> Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def me(client: AsyncClient, access_token: str) -> Response:
    return await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"})


# --- Registration ------------------------------------------------------------------


async def test_register_logs_the_owner_in(client: AsyncClient) -> None:
    email = unique_email()
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email.upper(), "password": PASSWORD, "full_name": "Mona Ali"},
    )
    body = assert_status(response, 201)
    assert body["user"]["email"] == email
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60
    assert set(body["user"]) == {"id", "email", "full_name", "created_at"}  # no password hash

    profile = assert_status(await me(client, body["access_token"]), 200)
    assert profile["user"]["id"] == body["user"]["id"]
    assert profile["store_id"] is None


async def test_refresh_cookie_is_locked_down(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "password": PASSWORD, "full_name": "Mona"},
    )
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("refresh_token=")
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/api/v1/auth", "Max-Age="):
        assert attribute in cookie


async def test_passwords_and_refresh_tokens_are_stored_hashed(
    client: AsyncClient, owner_db: Database
) -> None:
    owner = await register(client)
    async with owner_db.system_transaction() as s:
        user = await s.get(User, owner.id)
        sessions = (
            await s.scalars(select(AuthSession).where(AuthSession.user_id == owner.id))
        ).all()
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert [x.refresh_token_hash for x in sessions] == [
        security.hash_refresh_token(owner.refresh_token)
    ]


async def test_email_can_only_register_once_in_any_letter_case(client: AsyncClient) -> None:
    owner = await register(client)
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": owner.email.upper(), "password": PASSWORD, "full_name": "Copy"},
    )
    assert assert_status(response, 409)["code"] == "email_taken"


async def test_simultaneous_sign_ups_with_one_email_create_one_account(
    client: AsyncClient,
) -> None:
    payload = {"email": unique_email(), "password": PASSWORD, "full_name": "Twin"}
    responses = await asyncio.gather(
        *(client.post("/api/v1/auth/register", json=payload) for _ in range(3))
    )
    assert sorted(r.status_code for r in responses) == [201, 409, 409]


@pytest.mark.parametrize(
    "fields", [{"password": "short"}, {"email": "not-an-email"}, {"full_name": ""}]
)
async def test_invalid_registration_is_rejected(client: AsyncClient, fields: dict) -> None:
    payload = {"email": unique_email(), "password": PASSWORD, "full_name": "Mona"} | fields
    assert_status(await client.post("/api/v1/auth/register", json=payload), 422)


# --- Login -------------------------------------------------------------------------


async def test_login_with_correct_password(client: AsyncClient) -> None:
    owner = await register(client)
    body = assert_status(await login(client, owner.email.upper()), 200)
    assert body["user"]["id"] == str(owner.id)
    assert_status(await me(client, body["access_token"]), 200)


async def test_wrong_password_and_unknown_email_look_the_same(client: AsyncClient) -> None:
    owner = await register(client)
    wrong_password = await login(client, owner.email, "not the password")
    unknown_email = await login(client, unique_email())
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert (
        wrong_password.json()
        == unknown_email.json()
        == {
            "detail": "Incorrect email or password.",
            "code": "invalid_credentials",
        }
    )
    assert "set-cookie" not in wrong_password.headers


async def test_disabled_account_is_locked_out_immediately(
    client: AsyncClient, owner_db: Database
) -> None:
    owner = await register(client)
    async with owner_db.system_transaction() as s:
        await s.execute(update(User).where(User.id == owner.id).values(is_active=False))

    assert assert_status(await login(client, owner.email), 403)["code"] == "account_disabled"
    assert_status(await me(client, owner.access_token), 401)
    refresh = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", owner.refresh_token)
    assert_status(refresh, 401)


# --- Access tokens -----------------------------------------------------------------


@pytest.mark.parametrize("header", [None, "Bearer", "Bearer not-a-token", "Basic abc"])
async def test_requests_without_a_valid_token_are_rejected(
    client: AsyncClient, header: str | None
) -> None:
    headers = {"Authorization": header} if header else {}
    response = await client.get("/api/v1/auth/me", headers=headers)
    assert_status(response, 401)
    assert response.headers["www-authenticate"] == "Bearer"


async def test_expired_access_token_is_rejected(client: AsyncClient) -> None:
    owner = await register(client)
    claims = security.decode_access_token(owner.access_token)
    expired = security.create_access_token(claims.user_id, claims.session_id, timedelta(seconds=-1))
    assert assert_status(await me(client, expired), 401)["code"] == "session_invalid"


async def test_token_for_a_session_of_another_user_is_rejected(client: AsyncClient) -> None:
    """A token is only valid for the user whose session it names."""
    owner = await register(client)
    claims = security.decode_access_token(owner.access_token)
    forged = security.create_access_token(uuid.uuid4(), claims.session_id)
    assert_status(await me(client, forged), 401)


# --- Refresh and logout ------------------------------------------------------------


async def test_refresh_rotates_the_refresh_token(client: AsyncClient) -> None:
    owner = await register(client)
    first = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", owner.refresh_token)
    body = assert_status(first, 200)
    new_refresh_token = first.cookies["refresh_token"]
    assert new_refresh_token != owner.refresh_token
    assert_status(await me(client, body["access_token"]), 200)

    # The old refresh token no longer works; the new one does.
    reused = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", owner.refresh_token)
    assert assert_status(reused, 401)["code"] == "session_invalid"
    again = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", new_refresh_token)
    assert_status(again, 200)


async def test_a_refresh_token_can_be_used_only_once_even_at_the_same_time(
    client: AsyncClient,
) -> None:
    owner = await register(client)
    client.cookies.clear()
    cookie = {"Cookie": f"refresh_token={owner.refresh_token}"}
    responses = await asyncio.gather(
        *(client.post("/api/v1/auth/refresh", headers=cookie) for _ in range(5))
    )
    assert sorted(r.status_code for r in responses) == [200, 401, 401, 401, 401]


async def test_refresh_without_a_cookie_is_rejected(client: AsyncClient) -> None:
    client.cookies.clear()
    assert_status(await client.post("/api/v1/auth/refresh"), 401)


async def test_expired_login_session_cannot_be_refreshed(
    client: AsyncClient, owner_db: Database
) -> None:
    owner = await register(client)
    async with owner_db.system_transaction() as s:
        await s.execute(
            update(AuthSession)
            .where(AuthSession.user_id == owner.id)
            .values(expires_at=AuthSession.expires_at - timedelta(days=31))
        )
    refresh = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", owner.refresh_token)
    assert_status(refresh, 401)
    assert_status(await me(client, owner.access_token), 401)


async def test_logout_ends_the_session_immediately(client: AsyncClient) -> None:
    owner = await register(client)
    response = await post_with_refresh_cookie(client, "/api/v1/auth/logout", owner.refresh_token)
    assert_status(response, 204)
    assert 'refresh_token=""' in response.headers["set-cookie"]  # cookie removed

    # Both the refresh token and the still-unexpired access token stop working.
    refresh = await post_with_refresh_cookie(client, "/api/v1/auth/refresh", owner.refresh_token)
    assert_status(refresh, 401)
    assert_status(await me(client, owner.access_token), 401)


async def test_logout_only_ends_that_one_session(client: AsyncClient) -> None:
    owner = await register(client)
    laptop = assert_status(await login(client, owner.email), 200)
    await post_with_refresh_cookie(client, "/api/v1/auth/logout", owner.refresh_token)
    assert_status(await me(client, laptop["access_token"]), 200)


async def test_logout_without_a_cookie_is_harmless(client: AsyncClient) -> None:
    client.cookies.clear()
    assert_status(await client.post("/api/v1/auth/logout"), 204)
