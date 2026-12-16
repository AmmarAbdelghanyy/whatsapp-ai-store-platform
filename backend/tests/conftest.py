"""Shared fixtures.

Integration tests need the PostgreSQL test database from `docker compose up -d`. If it is
not reachable they are skipped with a message, so unit tests still run anywhere.
"""

import socket
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.db import Database

BACKEND_DIR = Path(__file__).resolve().parents[1]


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
