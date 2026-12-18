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

## API

Interactive documentation runs at http://localhost:8000/docs while the server is running.

| Endpoint | Login needed | What it does |
|---|---|---|
| `POST /api/v1/auth/register` | No | Creates an owner account and logs it in |
| `POST /api/v1/auth/login` | No | Logs in with email and password |
| `POST /api/v1/auth/refresh` | Refresh cookie | Gives a new access token and a new refresh cookie |
| `POST /api/v1/auth/logout` | Refresh cookie | Ends this login session |
| `GET /api/v1/auth/me` | Yes | The logged-in owner, and their `store_id` (null until the store is created) |
| `POST /api/v1/stores` | Yes | Creates the owner's store (one per account) |
| `GET /api/v1/stores/me` | Yes, and a store | The store profile and its subscription status |
| `PATCH /api/v1/stores/me` | Yes, and a store | Changes store settings: profile, working hours, default shipping fee, free-shipping threshold, low-stock level, AI agent on/off |
| `GET /api/v1/products` | Yes, and a store | Products with their variants. Search (`q`), `category`, `is_active`, `limit`, `offset` |
| `GET /api/v1/products/categories` | Yes, and a store | Categories already used, for a category picker |
| `POST /api/v1/products` | Yes, and a store | Creates a product with at least one variant |
| `GET`, `PATCH`, `DELETE /api/v1/products/{id}` | Yes, and a store | Reads, changes or deletes one product |
| `POST /api/v1/products/{id}/variants` | Yes, and a store | Adds a variant (e.g. a new size) |
| `PATCH`, `DELETE /api/v1/products/{id}/variants/{variant_id}` | Yes, and a store | Changes or deletes a variant |
| `POST /api/v1/products/{id}/variants/{variant_id}/stock` | Yes, and a store | Restocks, removes stock, or sets a counted total |
| `GET /api/v1/products/{id}/variants/{variant_id}/stock-history` | Yes, and a store | Every stock change for a variant, newest first |
| `GET /api/v1/shipping/governorates` | Yes, and a store | Egypt's 27 governorates: codes and Arabic and English names |
| `GET`, `POST /api/v1/shipping/zones` | Yes, and a store | The store's shipping zones, or adds one (one per governorate) |
| `PATCH`, `DELETE /api/v1/shipping/zones/{zone_id}` | Yes, and a store | Changes or removes a zone |
| `GET /api/v1/shipping/quote?governorate=&subtotal=` | Yes, and a store | The shipping fee and total for a delivery, worked out as for orders |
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

### Products, variants and stock

- **A product** holds what all its versions share: name, description, category, base price and free-form `attributes` the AI agent can mention (`{"material": "cotton"}`).
- **A variant** is one sellable version, for example `{"size": "M", "color": "Black"}`. Option names are stored lowercase. Each variant has its own stock, an optional SKU (unique within the store) and an optional price that overrides the base price. A product with a single version has one variant with `options: {}`. Variants keep the order they were added in.
- **Stock changes go only through the stock endpoint.** Send `{"delta": 10}` to add, `{"delta": -2}` to remove, or `{"set_to": 7}` after counting. Each change writes an `inventory_movements` row in the same transaction. The variant row is locked during the change, so simultaneous changes never get lost and stock never goes below zero.
- **`low_stock`** is true for active variants at or below the store's `low_stock_threshold` (3 by default).
- **Deleting:** a product or variant that was never ordered is deleted together with its stock history. The audit log keeps a snapshot. One that appears in an order can't be deleted (`409 product_has_orders`), so old orders stay intact. Set `is_active: false` instead to hide it from customers.
- **Partial updates:** `PATCH` changes only the fields you send. Send `null` to clear an optional field. Unknown fields are rejected (422), so typos don't pass silently.
- **Audit log:** creates, updates and deletes are recorded in `audit_logs` with the changed fields (`{"from": ..., "to": ...}`).

### Shipping zones and fees

The backend works out every shipping fee (SRS 4.6.5), so the AI agent only quotes backend figures:

1. The store's **shipping zone** for the delivery governorate: a fee and an optional delivery time in days.
2. Otherwise the store's **`default_shipping_fee`** (store settings).
3. Otherwise the store **doesn't deliver there**: `delivers` is false, no order can be prepared, and the agent offers a human instead.

The fee is zero when the subtotal reaches the store's **`free_shipping_threshold`**. Governorates are fixed codes (`cairo`, `giza`, `alexandria`…) from `app/core/governorates.py`; the agent maps what customers write to a code. `GET /api/v1/shipping/quote` uses the same function that orders will use.

### The AI agent switch

`agent_enabled` can be switched on only while the store has a **connected WhatsApp number** (SRS 4.1); otherwise `PATCH /api/v1/stores/me` answers `409 whatsapp_not_connected` and saves nothing. Switching it off always works. Numbers are claimed with a code in the WhatsApp milestone; until then tests add one directly. The agent answers only while the switch is on and the subscription is active or in its grace period.

### Subscriptions

There is no billing and no automatic trial in the MVP: a platform operator activates and extends subscriptions with the operator commands below (SRS 3.3, 4.12). A new store starts with state `none`, so its dashboard works but the AI agent doesn't answer yet.

After a subscription ends, the store is in a grace period for `SUBSCRIPTION_GRACE_DAYS` (7). During that time the AI agent still answers. After it, the agent is off. The owner keeps dashboard access throughout, and reactivating loses no data. `GET /api/v1/stores/me` shows `state` (`active`, `grace`, `expired` or `none`) and `agent_allowed`.

### Operator commands

The MVP has no admin dashboard, so a team member runs these from `backend/`. They use `DATABASE_URL` and write every change to the store's audit log with actor `operator`.

```bash
uv run python -m app.ops subscription show --owner-email owner@example.com
uv run python -m app.ops subscription extend --owner-email owner@example.com --plan monthly
uv run python -m app.ops subscription extend --store-id <store id> --plan yearly --count 2
uv run python -m app.ops subscription extend --owner-email owner@example.com --plan trial --days 14
```

While a store is active, a new period joins on to the current one, so no day is lost. If it is in its grace period or expired, the new period starts now. Commands for WhatsApp numbers and claim codes come with the WhatsApp milestone ([07 WhatsApp](../docs/architecture/07-whatsapp.md)).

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
├── ops/               operator commands: python -m app.ops
├── core/              config, database, store context, ORM helpers, governorates
├── api/               health checks (more routers come per module)
├── modules/           one folder per business module, each with models.py
├── channels/          WhatsApp: numbers, claim codes, templates (models, connection check)
└── agent/             AI agent (pending_actions model for now)
migrations/            Alembic migrations
tests/
├── unit/              no database needed
└── integration/       real PostgreSQL: schema, isolation, constraints
```
