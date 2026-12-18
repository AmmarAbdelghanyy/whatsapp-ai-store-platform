# AI-Powered Multi-Tenant SaaS Platform for WhatsApp-Based Stores

Graduation project. Store owners link a WhatsApp Business number to their store, and a locally hosted AI agent answers customers in Egyptian Arabic, recommends products, checks stock and creates cash-on-delivery orders. Owners manage products, shipping zones, orders, conversations and human handoffs from a web dashboard. The first target market is clothing stores.

In the MVP the platform team provides the WhatsApp numbers and owners claim one with a one-time code. In production, owners connect their own numbers through Meta's Embedded Signup.

## Planned stack

| Component           | Technology                  |
|---------------------|-----------------------------|
| Frontend            | React                       |
| Backend             | Python + FastAPI            |
| Agent orchestration | LangGraph                   |
| LLM                 | Locally hosted open-weight model chosen by benchmark (Qwen is a candidate), via vLLM or Ollama |
| Database            | PostgreSQL with pgvector    |
| Messaging           | WhatsApp Business Cloud API |
| Knowledge retrieval | RAG over store policies and FAQs (pgvector) |

## Architecture in one paragraph

A modular monolith: one FastAPI codebase run as an API server and a background worker. PostgreSQL (with pgvector) holds all state, and row-level security keeps each store's data separate. The AI agent is a LangGraph graph running in the worker. It reads prices and stock only through backend tools, and it can only create or change orders after the customer confirms. The LLM is served locally by vLLM or Ollama. WhatsApp is connected through a channel adapter, so the agent can also be tested without it. Every outgoing WhatsApp message passes one send service that applies the 24-hour window rules.

See [docs/architecture](docs/architecture/README.md) for the diagrams and decisions.

## Progress

| Milestone (SRS v1.1 §11) | Status |
|---|---|
| 1. WhatsApp feasibility spike | For the team to do in Meta's dashboard ([checklist](docs/architecture/07-whatsapp.md#feasibility-spike-srs-milestone-1)) |
| 2. Backend foundation and database design | Done: full schema (23 tables), row-level security, database rules for the order lifecycle and WhatsApp numbers |
| 3. Authentication and tenant isolation | Done: sign-up, login, refresh, logout, store creation, per-request store isolation, operator commands for subscriptions |
| 4. Store, product, and shipping-zone management | Done: store settings, products and variants, stock changes with history, shipping zones and fee quotes, agent switch tied to a connected WhatsApp number |
| 5. Inventory and order management | Next |

## Run locally

You need Docker Desktop and [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d          # PostgreSQL 17 + pgvector
cd backend
uv sync                       # dependencies
uv run alembic upgrade head   # database tables
uv run pytest                 # tests
uv run uvicorn app.main:app --reload
```

Details in [backend/README.md](backend/README.md).

## Documentation

- [Software Requirements Specification](docs/SRS.md)
- [Backend setup and database](backend/README.md)
- [System architecture](docs/architecture/README.md)
  - [01 Backend modules](docs/architecture/01-backend-modules.md)
  - [02 Message flows](docs/architecture/02-message-flows.md)
  - [03 AI agent](docs/architecture/03-ai-agent.md)
  - [04 Data model](docs/architecture/04-data-model.md)
  - [05 Deployment](docs/architecture/05-deployment.md)
  - [06 File structure](docs/architecture/06-file-structure.md)
  - [07 WhatsApp integration](docs/architecture/07-whatsapp.md)
