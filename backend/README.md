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

> **Database created before 18 December 2026?** The initial migration was updated for SRS v1.1 before its first release. Reset the local database with the command above, then run `uv run alembic upgrade head` again.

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
| channels | `whatsapp_connections`, `claim_codes`, `whatsapp_templates` | No (needed to route webhooks and claim numbers) |
| shipping | `shipping_zones` | Yes |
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

Without a store, `store_transaction()` raises `NoStoreContextError`, and plain queries on store tables return no rows. The tests in `tests/integration/test_tenant_isolation.py` check this for all 16 store tables.

### Rules the database enforces

Besides store isolation, check constraints and unique indexes back up the business rules from SRS v1.1, so a bug in application code can't break them:

- **Order lifecycle** (§4.6.1): statuses `new`, `confirmed`, `shipped`, `delivered`, `cancelled`, `rejected`, each tied to its timestamp column. A customer cancellation can't exist on an order that was ever confirmed. The allowed transitions are in `ORDER_TRANSITIONS` in `app/modules/orders/models.py`.
- **WhatsApp numbers** (§6.4): one number per store and one store per number. An `available` number has no store, and any other status has one. Each number has at most one unused claim code.
- **Shipping** (§4.6.5): one zone per governorate per store. Governorates are one of the 27 codes in `app/core/governorates.py`.
- **Stock**: never below zero, and every change has an `inventory_movements` row.

The tests are in `tests/integration/test_constraints.py`, `test_order_lifecycle_constraints.py` and `test_whatsapp_tables.py`.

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
├── core/              config, database, store context, ORM helpers, governorates
├── api/               health checks (more routers come per module)
├── modules/           one folder per business module, each with models.py
├── channels/          WhatsApp: numbers, claim codes, templates (models for now)
└── agent/             AI agent (pending_actions model for now)
migrations/            Alembic migrations
tests/
├── unit/              no database needed
└── integration/       real PostgreSQL: schema, isolation, constraints
```
