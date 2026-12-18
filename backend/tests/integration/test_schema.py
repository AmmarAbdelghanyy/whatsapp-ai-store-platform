"""The database schema matches the models, and every store table is protected by RLS."""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.all_models import Base
from app.core.db import Database
from app.core.orm import TENANT_INFO_KEY

pytestmark = pytest.mark.integration

# Tables with a store_id that are deliberately not under RLS: they are read before the
# store is known (subscription check, webhook routing). See docs/architecture/04-data-model.md.
ROUTING_TABLES_WITH_STORE_ID = {"subscriptions", "whatsapp_connections"}


async def test_models_match_migrations(owner_db: Database) -> None:
    def diff(sync_conn):
        return compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)

    async with owner_db.engine.connect() as conn:
        differences = await conn.run_sync(diff)
    assert differences == [], f"Models and migrations differ, generate a migration: {differences}"


async def test_every_store_table_has_forced_row_level_security(owner_db: Database) -> None:
    async with owner_db.system_transaction() as s:
        with_store_id = set(
            (
                await s.execute(
                    text(
                        "SELECT table_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND column_name = 'store_id'"
                    )
                )
            ).scalars()
        )
        protected = set(
            (
                await s.execute(
                    text(
                        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                        "AND relkind = 'r' AND relrowsecurity AND relforcerowsecurity"
                    )
                )
            ).scalars()
        )
        with_policy = set(
            (
                await s.execute(
                    text("SELECT tablename FROM pg_policies WHERE policyname = 'store_isolation'")
                )
            ).scalars()
        )

    marked_in_models = {
        t.name for t in Base.metadata.tables.values() if t.info.get(TENANT_INFO_KEY)
    }
    assert with_store_id - ROUTING_TABLES_WITH_STORE_ID == protected
    assert protected == with_policy == marked_in_models
    assert len(protected) == 16


async def test_application_role_cannot_bypass_rls(app_db: Database) -> None:
    async with app_db.system_transaction() as s:
        row = (
            await s.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).one()
    assert row.rolsuper is False
    assert row.rolbypassrls is False
