"""Settings, read from environment variables or a .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # The backend can be started from the repository root or from backend/, so look in both.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: str = "development"

    # The API server and worker connect with the restricted role that RLS applies to.
    database_url: str = "postgresql+asyncpg://wastore_app:wastore_app@localhost:5432/wastore"
    # Alembic connects as the table owner.
    migrations_database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/wastore"

    # Automated tests use their own database (created by deploy/postgres/init).
    test_database_url: str = (
        "postgresql+asyncpg://wastore_app:wastore_app@localhost:5432/wastore_test"
    )
    test_migrations_database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/wastore_test"
    )

    # Days the agent keeps answering after a subscription ends (SRS 4.11).
    subscription_grace_days: int = 7


@lru_cache
def get_settings() -> Settings:
    return Settings()
