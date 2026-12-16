# AI-Powered Multi-Tenant SaaS Platform for WhatsApp-Based Stores

Graduation project. Store owners connect their WhatsApp Business number and a locally hosted AI agent answers customers, recommends products, checks stock and creates cash-on-delivery orders. Owners manage products, orders, conversations and human handoffs from a web dashboard. The first target market is clothing stores.

## Planned stack

| Component           | Technology                  |
|---------------------|-----------------------------|
| Frontend            | React                       |
| Backend             | Python + FastAPI            |
| Agent orchestration | LangGraph                   |
| LLM                 | Qwen (candidate), via vLLM or Ollama |
| Database            | PostgreSQL                  |
| Messaging           | WhatsApp Business Cloud API |
| Knowledge retrieval | RAG                         |

## Architecture in one paragraph

A modular monolith: one FastAPI codebase run as an API server and a background worker. PostgreSQL (with pgvector) holds all state, and row-level security keeps each store's data separate. The AI agent is a LangGraph graph running in the worker. It reads prices and stock only through backend tools, and it can only create or change orders after the customer confirms. The LLM is served locally by vLLM or Ollama. WhatsApp is connected through a channel adapter, so the agent can also be tested without it.

See [docs/architecture](docs/architecture/README.md) for the diagrams and decisions.

## Progress

| Milestone (SRS §11) | Status |
|---|---|
| 1. Backend foundation and database design | Done: full schema (20 tables), row-level security |
| 2. Authentication and tenant isolation | Done: sign-up, login, refresh, logout, store creation with trial, per-request store isolation |
| 3. Store and product management | Done: store settings, products and variants, stock changes with history |
| 4. Inventory and order management | Next |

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
