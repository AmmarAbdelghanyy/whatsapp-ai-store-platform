"""Queries on users and auth_sessions. These tables are not store-scoped (login happens
before the store is known), so they run in system transactions."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import AuthSession, User


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email))


async def add_user(
    session: AsyncSession, *, email: str, password_hash: str, full_name: str
) -> User:
    user = User(email=email, password_hash=password_hash, full_name=full_name)
    session.add(user)
    await session.flush()
    return user


async def set_password_hash(session: AsyncSession, user_id: uuid.UUID, password_hash: str) -> None:
    await session.execute(
        update(User).where(User.id == user_id).values(password_hash=password_hash)
    )


async def add_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    refresh_token_hash: str,
    expires_at: datetime,
    user_agent: str | None,
    ip_address: str | None,
) -> AuthSession:
    auth_session = AuthSession(
        user_id=user_id,
        refresh_token_hash=refresh_token_hash,
        expires_at=expires_at,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    session.add(auth_session)
    await session.flush()
    return auth_session


async def rotate_session(
    session: AsyncSession,
    *,
    old_hash: str,
    new_hash: str,
    now: datetime,
    expires_at: datetime,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Swaps a valid refresh token for a new one in a single statement, so two requests
    can't both use the same token. Returns (session id, user id), or None if the token is
    unknown, expired, revoked, or belongs to a disabled account."""
    active_users = select(User.id).where(User.is_active)
    row = (
        await session.execute(
            update(AuthSession)
            .where(
                AuthSession.refresh_token_hash == old_hash,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
                AuthSession.user_id.in_(active_users),
            )
            .values(refresh_token_hash=new_hash, last_used_at=now, expires_at=expires_at)
            .returning(AuthSession.id, AuthSession.user_id)
        )
    ).one_or_none()
    return (row.id, row.user_id) if row else None


async def revoke_session(session: AsyncSession, *, token_hash: str, now: datetime) -> None:
    await session.execute(
        update(AuthSession)
        .where(AuthSession.refresh_token_hash == token_hash, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def get_user_for_session(
    session: AsyncSession, *, session_id: uuid.UUID, user_id: uuid.UUID, now: datetime
) -> User | None:
    """The user, if this login session is still valid and the account is active."""
    return await session.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.id == session_id,
            User.id == user_id,
            User.is_active,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
