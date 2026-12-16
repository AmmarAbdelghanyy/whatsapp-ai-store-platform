import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core import security
from app.core.config import DEVELOPMENT_JWT_SECRET, Settings, get_settings


def test_password_hash_is_argon2_and_verifies() -> None:
    hashed = security.hash_password("s3cret-password")
    assert hashed.startswith("$argon2id$")
    assert "s3cret-password" not in hashed
    assert security.verify_password("s3cret-password", hashed) == (True, None)
    assert security.verify_password("wrong-password", hashed)[0] is False


async def test_unknown_user_check_still_hashes_and_fails() -> None:
    assert await security.verify_password_async("anything", None) == (False, None)


def test_access_token_round_trip() -> None:
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    claims = security.decode_access_token(security.create_access_token(user_id, session_id))
    assert claims == security.AccessTokenClaims(user_id=user_id, session_id=session_id)


def test_expired_access_token_is_rejected() -> None:
    token = security.create_access_token(uuid.uuid4(), uuid.uuid4(), timedelta(seconds=-1))
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(token)


def _sign(claims: dict, key: str | None = None, algorithm: str = "HS256") -> str:
    secret = key or get_settings().jwt_secret.get_secret_value()
    return jwt.encode(claims, secret, algorithm=algorithm)


def _claims(**overrides: object) -> dict:
    now = datetime.now(UTC)
    claims = {
        "sub": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(_sign(_claims(), key="x" * 40), id="signed-with-another-key"),
        pytest.param(_sign(_claims(type="refresh")), id="wrong-token-type"),
        pytest.param(_sign(_claims(sid=None)), id="missing-session"),
        pytest.param(_sign(_claims(sub="not-a-uuid")), id="bad-user-id"),
        pytest.param(jwt.encode(_claims(), None, algorithm="none"), id="unsigned"),
        pytest.param("not.a.jwt", id="garbage"),
    ],
)
def test_bad_access_tokens_are_rejected(token: str) -> None:
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(token)


def test_tampered_access_token_is_rejected() -> None:
    token = security.create_access_token(uuid.uuid4(), uuid.uuid4())
    header, payload, signature = token.split(".")
    other = security.create_access_token(uuid.uuid4(), uuid.uuid4()).split(".")[1]
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(f"{header}.{other}.{signature}")


def test_refresh_tokens_are_random_and_stored_as_hashes() -> None:
    first, second = security.new_refresh_token(), security.new_refresh_token()
    assert first != second and len(first) >= 43  # 256 bits
    digest = security.hash_refresh_token(first)
    assert digest != first and len(digest) == 64
    assert digest == security.hash_refresh_token(first)


def test_production_refuses_the_development_secret() -> None:
    with pytest.raises(ValidationError, match="Set JWT_SECRET"):
        Settings(environment="production", jwt_secret=DEVELOPMENT_JWT_SECRET)
    with pytest.raises(ValidationError, match="at least 32"):
        Settings(jwt_secret="too-short")
    assert Settings(environment="production", jwt_secret="p" * 48).environment == "production"
