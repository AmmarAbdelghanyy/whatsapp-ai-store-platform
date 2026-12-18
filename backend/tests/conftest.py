"""Shared fixtures.

Integration tests need the PostgreSQL test database from `docker compose up -d`. If it is
not reachable they are skipped with a message, so unit tests still run anywhere.
"""

import socket
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy.engine import make_url

from app.api.deps import get_db
from app.core import security
from app.core.config import get_settings
from app.core.db import Database
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def fast_password_hashing() -> Iterator[None]:
    """Argon2 at production strength takes about 0.3 s per password, on purpose. Tests use
    the same algorithm with the smallest settings so the suite stays fast."""
    cheap = PasswordHash((Argon2Hasher(time_cost=1, memory_cost=1024, parallelism=1),))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(security, "_password_hash", cheap)
        yield


def _database_reachable(url: str) -> bool:
    parsed = make_url(url)
    try:
        with socket.create_connection((parsed.host or "localhost", parsed.port or 5432), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def migrated_database() -> None:
    """Rebuilds the test database schema once per test run: up, down, then up again,
    so the downgrade path is tested too."""
    settings = get_settings()
    if not _database_reachable(settings.test_migrations_database_url):
        pytest.skip("PostgreSQL test database not reachable. Start it with: docker compose up -d")

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.test_migrations_database_url)
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
async def app_db(migrated_database: None) -> AsyncIterator[Database]:
    """Connects as the restricted application role. Row-level security applies."""
    db = Database(get_settings().test_database_url)
    yield db
    await db.dispose()


@pytest.fixture(scope="session")
async def owner_db(migrated_database: None) -> AsyncIterator[Database]:
    """Connects as the owner (a superuser locally), which bypasses row-level security.
    Used only to set up test data across stores."""
    db = Database(get_settings().test_migrations_database_url)
    yield db
    await db.dispose()


@pytest.fixture
def api_app(app_db: Database) -> FastAPI:
    """The real API, connected to the test database as the restricted role."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: app_db
    return app


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    # https, because the refresh cookie is Secure and httpx only sends it over https.
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="https://testserver") as c:
        yield c
