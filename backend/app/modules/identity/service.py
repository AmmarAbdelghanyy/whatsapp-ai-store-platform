"""Registration, login and login sessions for store owners (SRS 4.1, 7.2)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.db import Database, violated_constraint
from app.core.errors import AuthenticationError, ConflictError, PermissionDeniedError
from app.modules.identity import repository
from app.modules.identity.models import User

_USER_AGENT_MAX = 500


class EmailAlreadyRegistered(ConflictError):
    code = "email_taken"
    message = "An account with this email already exists."


class InvalidCredentials(AuthenticationError):
    code = "invalid_credentials"
    message = "Incorrect email or password."


class AccountDisabled(PermissionDeniedError):
    code = "account_disabled"
    message = "This account has been disabled."


class InvalidSession(AuthenticationError):
    code = "session_invalid"
    message = "Your login has expired. Please log in again."


@dataclass(frozen=True)
class ClientInfo:
    """Where a login came from, shown to the owner in a future "active sessions" list."""

    user_agent: str | None = None
    ip_address: str | None = None


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    access_expires_in: int  # seconds
    refresh_token: str
    refresh_expires_at: datetime


@dataclass(frozen=True)
class AuthenticatedUser:
    id: uuid.UUID
    session_id: uuid.UUID
    email: str
    full_name: str


def _access_token(user_id: uuid.UUID, session_id: uuid.UUID) -> tuple[str, int]:
    lifetime = security.access_token_lifetime()
    token = security.create_access_token(user_id, session_id, lifetime)
    return token, int(lifetime.total_seconds())


async def _start_session(
    session: AsyncSession, user_id: uuid.UUID, client: ClientInfo
) -> IssuedTokens:
    refresh_token = security.new_refresh_token()
    expires_at = datetime.now(UTC) + security.refresh_token_lifetime()
    auth_session = await repository.add_session(
        session,
        user_id=user_id,
        refresh_token_hash=security.hash_refresh_token(refresh_token),
        expires_at=expires_at,
        user_agent=(client.user_agent or "")[:_USER_AGENT_MAX] or None,
        ip_address=client.ip_address,
    )
    access_token, expires_in = _access_token(user_id, auth_session.id)
    return IssuedTokens(access_token, expires_in, refresh_token, expires_at)


async def register(
    db: Database, *, email: str, password: str, full_name: str, client: ClientInfo
) -> tuple[User, IssuedTokens]:
    """Creates an owner account and logs it in. The email must already be lowercase."""
    password_hash = await security.hash_password_async(password)
    try:
        async with db.system_transaction() as s:
            user = await repository.add_user(
                s, email=email, password_hash=password_hash, full_name=full_name
            )
            tokens = await _start_session(s, user.id, client)
    except IntegrityError as exc:
        # The unique constraint decides, so two simultaneous sign-ups can't both succeed.
        if violated_constraint(exc) == "uq_users_email":
            raise EmailAlreadyRegistered() from exc
        raise
    return user, tokens


async def login(
    db: Database, *, email: str, password: str, client: ClientInfo
) -> tuple[User, IssuedTokens]:
    async with db.system_transaction() as s:
        user = await repository.get_user_by_email(s, email)

    matches, new_hash = await security.verify_password_async(
        password, user.password_hash if user else None
    )
    if user is None or not matches:
        raise InvalidCredentials()
    if not user.is_active:
        raise AccountDisabled()

    async with db.system_transaction() as s:
        if new_hash:  # hashing settings were upgraded since this password was saved
            await repository.set_password_hash(s, user.id, new_hash)
        tokens = await _start_session(s, user.id, client)
    return user, tokens


async def refresh(db: Database, refresh_token: str | None) -> IssuedTokens:
    """Exchanges a refresh token for a new access token and a new refresh token. The old
    refresh token stops working, so a stolen copy is only useful until the next refresh."""
    if not refresh_token:
        raise InvalidSession()
    new_token = security.new_refresh_token()
    now = datetime.now(UTC)
    expires_at = now + security.refresh_token_lifetime()
    async with db.system_transaction() as s:
        rotated = await repository.rotate_session(
            s,
            old_hash=security.hash_refresh_token(refresh_token),
            new_hash=security.hash_refresh_token(new_token),
            now=now,
            expires_at=expires_at,
        )
    if rotated is None:
        raise InvalidSession()
    session_id, user_id = rotated
    access_token, expires_in = _access_token(user_id, session_id)
    return IssuedTokens(access_token, expires_in, new_token, expires_at)


async def logout(db: Database, refresh_token: str | None) -> None:
    """Ends the login session. Its access tokens stop working immediately too."""
    if not refresh_token:
        return
    async with db.system_transaction() as s:
        await repository.revoke_session(
            s, token_hash=security.hash_refresh_token(refresh_token), now=datetime.now(UTC)
        )


async def authenticate(db: Database, access_token: str) -> AuthenticatedUser:
    """Checks an access token and that its login session and account are still active."""
    try:
        claims = security.decode_access_token(access_token)
    except security.InvalidTokenError as exc:
        raise InvalidSession() from exc
    async with db.system_transaction() as s:
        user = await repository.get_user_for_session(
            s, session_id=claims.session_id, user_id=claims.user_id, now=datetime.now(UTC)
        )
    if user is None:
        raise InvalidSession()
    return AuthenticatedUser(
        id=user.id, session_id=claims.session_id, email=user.email, full_name=user.full_name
    )


async def find_user_id_by_email(db: Database, email: str) -> uuid.UUID | None:
    """For operator commands, which name a store by its owner's email."""
    async with db.system_transaction() as s:
        user = await repository.get_user_by_email(s, email.strip().lower())
    return user.id if user else None


async def get_user(db: Database, user_id: uuid.UUID) -> User:
    async with db.system_transaction() as s:
        user = await repository.get_user(s, user_id)
    if user is None:
        raise InvalidSession()
    return user
