# Backend

FastAPI API server and (later) background worker. Architecture: [docs/architecture](../docs/architecture/README.md).

## First-time setup

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and [uv](https://docs.astral.sh/uv/).

```bash
# From the repository root: start PostgreSQL 17 with pgvector
docker compose up -d

# From backend/: install dependencies (uv also installs Python 3.12 if needed)
cd backend
uv sync

# Create the tables
uv run alembic upgrade head

# Start the API on http://localhost:8000 (interactive docs at /docs)
uv run uvicorn app.main:app --reload
```

Settings come from environment variables or a `.env` file in the repository root. Copy `.env.example` to `.env`; the defaults already match `docker-compose.yml`.

## Everyday commands

| Task | Command (from `backend/`) |
|---|---|
| Run all tests | `uv run pytest` |
| Run only fast tests (no database) | `uv run pytest tests/unit` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format .` |
| Apply migrations | `uv run alembic upgrade head` |
| Create a migration after changing models | `uv run alembic revision --autogenerate -m "what changed" --rev-id 0002` |
| Check models and migrations match | `uv run alembic check` |
| Reset the local database completely | `docker compose down -v && docker compose up -d` (from the root) |

Integration tests use the separate `wastore_test` database and rebuild its schema on every run. If PostgreSQL isn't running they are skipped with a message.

## Database

Two database roles, created by `deploy/postgres/init/`:

| Role | Used by | Row-level security |
|---|---|---|
| `postgres` | Alembic migrations (table owner) | Bypassed |
| `wastore_app` | API server and worker | **Always enforced** |

### Tables

| Module | Tables | Row-level security |
|---|---|---|
| identity | `users`, `auth_sessions` | No (needed for login) |
| stores | `stores`, `subscriptions` | No (needed to find the store) |
| channels | `whatsapp_accounts` | No (needed to route webhooks) |
| catalog | `products`, `product_variants`, `inventory_movements` | Yes |
| customers | `customers`, `customer_addresses` | Yes |
| orders | `orders`, `order_items` | Yes |
| conversations | `conversations`, `messages`, `handoffs` | Yes |
| agent | `pending_actions` | Yes |
| knowledge | `knowledge_documents`, `knowledge_chunks` (pgvector) | Yes |
| notifications | `notifications` | Yes |
| audit | `audit_logs` | Yes |

### How store isolation works in code

```python
from app.core.db import get_database
from app.core.tenancy import store_context

db = get_database()

# Dashboard and webhook code sets the store once, from a trusted source...
with store_context(store_id):
    # ...and every query inside only sees that store's rows.
    async with db.store_transaction() as session:
        products = (await session.execute(select(Product))).scalars().all()
```

Without a store, `store_transaction()` raises `NoStoreContextError`, and plain queries on store tables return no rows. The tests in `tests/integration/test_tenant_isolation.py` check this for all 15 store tables.

### Adding a store-scoped table

1. Inherit `StoreScoped` and use `tenant_table_args(...)` for `__table_args__`.
2. Point at other store tables with `same_store_fk(...)`, never a plain foreign key.
3. Generate the migration, then add the table to the migration's RLS setup (see `TENANT_TABLES` in `0001_initial_schema.py`).
4. `tests/integration/test_schema.py` fails if a table has a `store_id` but no RLS.

## Layout

```text
app/
├── main.py            API entry point
├── all_models.py      imports every model (for Alembic and tests)
├── core/              config, database, store context, ORM helpers
├── api/               health checks (more routers come per module)
├── modules/           one folder per business module, each with models.py
├── channels/          WhatsApp adapter
└── agent/             AI agent (pending_actions model for now)
migrations/            Alembic migrations
tests/
├── unit/              no database needed
└── integration/       real PostgreSQL: schema, isolation, constraints
```
