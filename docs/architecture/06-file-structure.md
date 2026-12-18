# 06 · File structure

One repository (a monorepo) holds the backend, the dashboard, the deployment files and the documentation. This is the **planned** layout. Folders are created as each milestone starts (milestone numbers as in SRS v1.1 §11). Milestone 2 created `backend/` (core, every module's `models.py`, migrations, tests), `deploy/postgres/` and `docker-compose.yml`. Milestone 3 added `core/security.py`, `core/errors.py`, `api/deps.py`, `api/routes.py`, `ops/` (operator commands), and the full module files for `identity` and `stores`. Milestone 4 added `core/fields.py` (shared input rules), the full `catalog` and `shipping` modules, and `channels/whatsapp/service.py` (whether a store's number is connected).

```text
whatsapp-ai-store-platform/
├── README.md
├── .gitignore
├── .env.example                   # every setting, with placeholder values
├── docker-compose.yml             # local development: PostgreSQL + pgvector, Mailpit
├── docker-compose.prod.yml        # server: caddy, web, api, worker, postgres
│
├── docs/
│   ├── SRS.md                     # requirements
│   └── architecture/              # these documents
│
├── backend/                       # Python: API server and worker
│   ├── pyproject.toml             # dependencies, managed with uv
│   ├── uv.lock
│   ├── Dockerfile                 # one image, started as api or worker
│   ├── alembic.ini
│   ├── migrations/                # Alembic: tables, indexes, RLS policies
│   │   └── versions/
│   ├── app/
│   │   ├── main.py                # API entry point: FastAPI app, routers, middleware
│   │   ├── worker.py              # worker entry point: jobs and schedules
│   │   ├── all_models.py          # imports every model, for Alembic and tests
│   │   ├── ops/                   # operator commands: python -m app.ops (numbers, claim codes, subscriptions)
│   │   │
│   │   ├── core/                  # shared infrastructure, imports nothing below
│   │   │   ├── config.py          # settings from environment variables
│   │   │   ├── db.py              # engine, sessions, store-scoped transactions
│   │   │   ├── orm.py             # SQLAlchemy base, shared columns, same-store foreign keys
│   │   │   ├── tenancy.py         # current store context
│   │   │   ├── governorates.py    # Egypt's 27 governorates: codes, Arabic and English names
│   │   │   ├── fields.py          # shared input rules (money, partial updates)
│   │   │   ├── security.py        # password hashing, JWT, token encryption
│   │   │   ├── events.py          # domain events, NOTIFY publisher
│   │   │   ├── jobs.py            # job queue setup
│   │   │   ├── realtime.py        # WebSocket hub fed by LISTEN
│   │   │   └── logging.py         # structured JSON logs
│   │   │
│   │   ├── modules/               # one folder per business module
│   │   │   ├── identity/          # models.py schemas.py repository.py service.py router.py
│   │   │   ├── stores/            # also: subscriptions.py (status and grace period)
│   │   │   ├── shipping/          # also: quote.py (fee rules, no database access)
│   │   │   ├── catalog/
│   │   │   ├── customers/
│   │   │   ├── orders/
│   │   │   ├── conversations/     # also: pipeline.py (inbound routing), handoff.py
│   │   │   ├── knowledge/         # also: chunking.py, retrieval.py
│   │   │   ├── notifications/     # also: email.py, email templates
│   │   │   ├── analytics/
│   │   │   └── audit/
│   │   │
│   │   ├── channels/
│   │   │   ├── base.py            # ChannelAdapter interface, InboundMessage, OutboundMessage
│   │   │   ├── whatsapp/          # webhook.py, parser.py, client.py (Graph API), linking.py (claim codes),
│   │   │   │                      # sender.py (24-hour window), templates.py, signup.py (Embedded Signup, production)
│   │   │   └── simulator/         # in-dashboard chat for testing the agent
│   │   │
│   │   ├── agent/
│   │   │   ├── graph.py           # LangGraph StateGraph: nodes and edges
│   │   │   ├── state.py           # AgentState
│   │   │   ├── llm.py             # OpenAI-compatible client for vLLM or Ollama
│   │   │   ├── nodes/             # load_context, confirmation_gate, handoff, send_reply...
│   │   │   ├── tools/             # catalog.py, shipping.py, orders.py, customers.py, knowledge.py, handoff.py
│   │   │   ├── guardrails/        # input.py, output.py, tool_policy.py
│   │   │   └── prompts/           # system prompt templates
│   │   │
│   │   └── api/
│   │       ├── deps.py            # current user, current store, database session
│   │       └── routes.py          # mounts every module router under /api/v1
│   │
│   └── tests/
│       ├── unit/                  # pure logic: totals, status rules, guardrail checks
│       ├── integration/           # real PostgreSQL: RLS, stock, orders, handoff, webhooks
│       └── agent_eval/            # scripted conversations to compare models
│
├── frontend/                      # React dashboard
│   ├── package.json
│   ├── vite.config.ts
│   ├── Dockerfile                 # builds static files for Caddy
│   └── src/
│       ├── main.tsx
│       ├── app/                   # router, providers, layout, auth guard
│       ├── api/                   # typed client generated from the backend's OpenAPI, WebSocket client
│       ├── features/              # one folder per dashboard area
│       │   ├── auth/              # register, login
│       │   ├── onboarding/        # store setup wizard, Connect WhatsApp (claim code; Embedded Signup later)
│       │   ├── products/          # products, variants, stock
│       │   ├── orders/
│       │   ├── conversations/     # inbox, live chat, 24-hour window indicator, handoff controls, simulator
│       │   ├── knowledge/         # policies and FAQ editor
│       │   ├── settings/          # store profile, working hours, shipping zones, agent on/off
│       │   └── dashboard/         # sales statistics, notifications
│       ├── components/            # shared UI components
│       └── lib/                   # helpers
│
├── deploy/
│   ├── caddy/Caddyfile            # HTTPS and routing
│   ├── postgres/init/             # local setup: restricted app role, test database, grants
│   └── llm/                       # vLLM and Ollama settings, chosen models
│
├── scripts/                       # seed demo data
│
└── .github/
    └── workflows/ci.yml           # lint and tests on every pull request
```

## Where does new code go?

| I'm adding… | Put it in |
|---|---|
| A new table | `models.py` of the module that owns it, plus an Alembic migration in `backend/migrations/versions/` |
| A new dashboard API endpoint | That module's `router.py`, with its logic in `service.py` |
| A business rule (stock, prices, order status) | That module's `service.py`, never in a router or an agent tool |
| A new agent tool | `backend/app/agent/tools/`. It calls a service and adds no new rules. |
| A guardrail check | `backend/app/agent/guardrails/` |
| A new messaging channel | A new folder in `backend/app/channels/` that implements `ChannelAdapter` |
| Something sent by email or shown as a notification | Raise a domain event in the service and handle it in `notifications` |
| A dashboard page | `frontend/src/features/<area>/` |
| Server or model configuration | `deploy/` |

## Naming conventions

- Python: `snake_case` files and functions, `PascalCase` classes. Formatted and linted with Ruff.
- Database: plural `snake_case` table names (`order_items`), `<table>_id` foreign keys, `created_at` and `updated_at` on every table.
- API: `/api/v1/<resource>` with plural nouns (`/api/v1/products/{id}`), JSON in `snake_case`.
- TypeScript: `PascalCase` components (`OrderTable.tsx`), `camelCase` functions. Formatted with Prettier and checked with ESLint.
- Branches: `feature/<short-name>`, `fix/<short-name>`, `docs/<short-name>`, merged into `main` through pull requests.
