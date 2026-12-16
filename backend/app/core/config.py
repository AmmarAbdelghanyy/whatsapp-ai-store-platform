"""Settings, read from environment variables or a .env file."""

from functools import lru_cache

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Only for local development and tests. Any other environment must set JWT_SECRET.
DEVELOPMENT_JWT_SECRET = "development-only-secret-do-not-use-in-production"
LOCAL_ENVIRONMENTS = {"development", "test"}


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

    # Dashboard login (SRS 7.2). Access tokens are short-lived JWTs sent in the
    # Authorization header; the refresh token lives in an HttpOnly cookie.
    jwt_secret: SecretStr = SecretStr(DEVELOPMENT_JWT_SECRET)
    access_token_minutes: int = 15
    # A login stays valid for this many days after it was last used.
    refresh_token_days: int = 30
    # Browsers send Secure cookies to http://localhost too, so this stays on locally.
    refresh_cookie_secure: bool = True

    # Every new store starts with a free trial (there is no billing in the MVP, SRS 4.11).
    trial_days: int = 14
    # Days the agent keeps answering after a subscription ends (SRS 4.11).
    subscription_grace_days: int = 7

    @model_validator(mode="after")
    def _check_secrets(self) -> "Settings":
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters long.")
        if self.environment not in LOCAL_ENVIRONMENTS and secret == DEVELOPMENT_JWT_SECRET:
            raise ValueError(
                f"Set JWT_SECRET: the development secret can't be used in '{self.environment}'."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
