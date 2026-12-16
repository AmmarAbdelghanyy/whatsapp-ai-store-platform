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

## API

Interactive documentation runs at http://localhost:8000/docs while the server is running.

| Endpoint | Login needed | What it does |
|---|---|---|
| `POST /api/v1/auth/register` | No | Creates an owner account and logs it in |
| `POST /api/v1/auth/login` | No | Logs in with email and password |
| `POST /api/v1/auth/refresh` | Refresh cookie | Gives a new access token and a new refresh cookie |
| `POST /api/v1/auth/logout` | Refresh cookie | Ends this login session |
| `GET /api/v1/auth/me` | Yes | The logged-in owner, and their `store_id` (null until the store is created) |
| `POST /api/v1/stores` | Yes | Creates the owner's store (one per account) with a free trial |
| `GET /api/v1/stores/me` | Yes, and a store | The store profile and its subscription status |
| `GET /health/live`, `GET /health/ready` | No | Process and database health |

Errors look like `{"detail": "Incorrect email or password.", "code": "invalid_credentials"}`. The dashboard can rely on `code`.

### How login works

1. **Register or log in.** The response has a short-lived **access token** (15 minutes). The response also sets a **refresh token** in an `HttpOnly`, `Secure`, `SameSite=Strict` cookie that the browser only sends to `/api/v1/auth`.
2. **Call the API** with `Authorization: Bearer <access token>`.
3. **When the access token expires**, call `POST /api/v1/auth/refresh`. This gives a new access token and replaces the refresh cookie. Each refresh token works once.
4. **Logout** revokes the login session, so its access tokens stop working at once and not after 15 minutes.

Each request checks that the login session is still valid and that the account is active. Passwords are hashed with Argon2. Only a SHA-256 hash of each refresh token is stored.

### How a request gets its store

Store endpoints declare the `CurrentStoreDep` dependency (in `app/api/deps.py`). It:

1. checks the access token and loads the owner,
2. looks up the owner's store in the database (never from the request body or URL),
3. sets the store context until the request ends.

Services then open `db.store_transaction()` without passing a store id, so row-level security limits every query to that store. `tests/integration/test_request_isolation.py` checks this through the real API, including concurrent requests from two stores.

```python
@router.get("/products")
async def list_products(_: CurrentStoreDep, db: DbDep) -> list[ProductOut]:
    return await catalog_service.list_products(db)  # only this store's products
```

### Subscriptions

Every new store starts with a 14-day trial (`TRIAL_DAYS`). After a subscription ends, the store is in a grace period for `SUBSCRIPTION_GRACE_DAYS` (7). During that time the AI agent still answers. After it, the agent is off. The owner keeps dashboard access throughout (SRS 4.11). `GET /api/v1/stores/me` shows `state` (`active`, `grace`, `expired` or `none`) and `agent_allowed`.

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
