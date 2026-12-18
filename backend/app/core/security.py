"""Password hashing and login tokens.

- Passwords: Argon2 (pwdlib's recommended settings). Hashing is slow on purpose, so the
  async helpers run it in a thread and keep the event loop free.
- Access tokens: JWT (HS256) holding the user id and the login session id. They live
  for a few minutes and are checked against the database on every request, so logging
  out or disabling an account takes effect immediately.
- Refresh tokens: random strings. Only their SHA-256 hash is stored, so a copy of the
  database can't be used to log in.
"""

import asyncio
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

_password_hash = PasswordHash.recommended()
_ALGORITHM = "HS256"
_ACCESS_TOKEN_TYPE = "access"


class InvalidTokenError(Exception):
    """The token is missing, malformed, expired or signed with another key."""


# --- Passwords ---------------------------------------------------------------------


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> tuple[bool, str | None]:
    """Returns (matches, new_hash). new_hash is set when the stored hash uses older
    settings and should be replaced."""
    return _password_hash.verify_and_update(password, password_hash)


@lru_cache
def _dummy_hash() -> str:
    return hash_password(secrets.token_urlsafe(16))


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(
    password: str, password_hash: str | None
) -> tuple[bool, str | None]:
    """Like verify_password. With no hash (unknown email) it still does the same amount of
    work and returns False, so response times don't reveal which emails are registered."""
    if password_hash is None:
        await asyncio.to_thread(verify_password, password, _dummy_hash())
        return False, None
    return await asyncio.to_thread(verify_password, password, password_hash)


# --- Access tokens -----------------------------------------------------------------


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    session_id: uuid.UUID


def create_access_token(
    user_id: uuid.UUID, session_id: uuid.UUID, expires_in: timedelta | None = None
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    lifetime = expires_in if expires_in is not None else access_token_lifetime()
    claims = {
        "sub": str(user_id),
        "sid": str(session_id),
        "type": _ACCESS_TOKEN_TYPE,
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=_ALGORITHM)


def decode_access_token(token: str) -> AccessTokenClaims:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "sid", "type"]},
        )
        if claims["type"] != _ACCESS_TOKEN_TYPE:
            raise InvalidTokenError("Not an access token.")
        return AccessTokenClaims(
            user_id=uuid.UUID(claims["sub"]), session_id=uuid.UUID(claims["sid"])
        )
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise InvalidTokenError(str(exc)) from exc


def access_token_lifetime() -> timedelta:
    return timedelta(minutes=get_settings().access_token_minutes)


# --- Refresh tokens ----------------------------------------------------------------


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    # Refresh tokens are 256 random bits, so a fast hash is enough (no salt or Argon2 needed).
    return hashlib.sha256(token.encode()).hexdigest()


def refresh_token_lifetime() -> timedelta:
    return timedelta(days=get_settings().refresh_token_days)
