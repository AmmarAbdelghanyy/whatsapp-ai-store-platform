# 01 · Backend modules

The backend is one Python package, `backend/app`, with two entry points built from the same code:

- `app.main`: the API server (dashboard REST API, WhatsApp webhook, WebSocket)
- `app.worker`: the background worker (agent runs, outgoing messages, emails, embeddings, scheduled checks)
- `app.ops`: command-line tools for the platform operator (WhatsApp numbers, claim codes, subscriptions), since the MVP has no admin dashboard (SRS §3.3)

Code is grouped by **business module** (catalog, orders, conversations…), not by technical layer, so everything about orders lives in one folder.

## Component diagram

```mermaid
flowchart TB
    subgraph entry["Entry points"]
        hook["WhatsApp webhook"]
        rest["Dashboard REST API<br/>+ WebSocket"]
        jobs["Worker jobs"]
        ops["Operator commands"]
    end

    subgraph channels["channels"]
        waad["whatsapp adapter<br/>webhook · claim codes · send service"]
        play["simulator adapter"]
    end

    conv["conversations<br/>inbound pipeline · who answers · handoff"]
    agent["agent<br/>LangGraph graph · tools · guardrails"]
    llm["LLM client<br/>OpenAI-compatible"]
    domain["Domain module services<br/>identity · stores · shipping · catalog · customers · orders<br/>knowledge · notifications · analytics · audit"]
    core["core<br/>config · database and tenancy · security · events · job queue"]

    hook --> waad
    rest -->|"simulator chat"| play
    rest -->|"connect WhatsApp"| waad
    ops -->|"numbers, claim codes"| waad
    ops -->|"subscriptions"| domain
    waad -->|"normalized messages"| conv
    play -->|"normalized messages"| conv
    jobs -->|"agent run"| conv
    conv -->|"run agent"| agent
    agent -->|"tool calls"| domain
    agent --> llm
    rest -->|"owner actions"| domain
    conv --> domain
    domain --> core
```

`conversations` is itself a domain module. It is drawn separately because it connects the channels to the agent: replies go back out through the same channel adapter the message came in on.

## Layers inside a module

Every module folder has the same five files, so anyone on the team knows where to look.

```mermaid
flowchart LR
    router["router.py<br/>HTTP endpoints"] --> service
    tools["agent tools"] --> service
    jobs["worker jobs"] --> service
    service["service.py<br/>business rules · transactions<br/>audit log · events"] --> repo["repository.py<br/>database queries"]
    repo --> models["models.py<br/>SQLAlchemy tables"]
    schemas["schemas.py<br/>Pydantic input and output"] -.-> router
    schemas -.-> service
```

| File | Contains | Must not contain |
|---|---|---|
| `models.py` | SQLAlchemy table classes for the tables this module owns | Business logic |
| `schemas.py` | Pydantic models for API input and output, and for agent tool arguments | Database access |
| `repository.py` | Queries. Every query runs in a store-scoped session. | Business rules, HTTP details |
| `service.py` | Business rules, validation, transactions, audit entries, domain events | HTTP or WhatsApp details |
| `router.py` | FastAPI endpoints that check input, call the service and shape the response | Queries, business rules |

## Modules

| Module | Owns tables | Responsibility |
|---|---|---|
| `identity` | `users`, `auth_sessions` | Registration, login, JWT tokens, refresh and logout, password hashing |
| `stores` | `stores`, `subscriptions` | Store profile, working hours, currency, agent on/off switch (only with a connected number), subscription status and grace period, operator activation and extension |
| `shipping` | `shipping_zones` | Governorate list, the store's shipping zones, default fee and free-shipping threshold, and the fee quote that orders and the agent use (SRS §4.6.5) |
| `catalog` | `products`, `product_variants`, `inventory_movements` | Products and variants (size, colour), prices, stock changes, product search, low-stock detection |
| `customers` | `customers`, `customer_addresses` | One customer record per store per WhatsApp number, names, saved addresses, order history |
| `orders` | `orders`, `order_items` | Create, modify and cancel orders with stock and status checks, the order lifecycle (SRS §4.6.1), owner status changes, totals |
| `conversations` | `conversations`, `messages`, `handoffs` | Inbound message pipeline, deciding whether the agent or a human answers, owner replies, the AI-paused flag, handoff and return to AI |
| `knowledge` | `knowledge_documents`, `knowledge_chunks` | Policies and FAQ text from the dashboard, chunking, embeddings, store-filtered retrieval |
| `notifications` | `notifications` | Dashboard notification feed and owner emails |
| `analytics` | none (reads `orders`, `order_items`) | Total sales, order counts, new and completed orders, best sellers |
| `audit` | `audit_logs` | Records important operations (SRS §7.6) |
| `channels` | `whatsapp_connections`, `claim_codes`, `whatsapp_templates` | WhatsApp: claim-code linking (MVP), Embedded Signup (production), webhook verification and parsing, the send service with the 24-hour window and templates ([07 WhatsApp](07-whatsapp.md)). Simulator: in-dashboard chat for testing the agent. |
| `agent` | `pending_actions` (plus LangGraph's checkpoint tables) | Agent graph, tools, confirmation gate, guardrails, prompts |
| `core` | job queue tables | Settings, database sessions and tenant context, security helpers, events, job queue, realtime hub, logging |

## Dependency rules

1. **Entry points call services.** Routers, agent tools and jobs never run queries themselves.
2. **Modules talk through services.** `orders` calls `catalog.service.take_stock()` when it creates an order; it never touches the catalog tables directly.
3. **`channels` and `agent` never import each other.** `conversations` connects them: it receives normalized messages from a channel, decides who answers, and sends replies back through the channel interface.
4. **Services take the current store from `TenantContext`.** They don't accept a `store_id` from callers outside `core`.
5. **`core` depends on nothing else.** It doesn't import modules, channels or the agent.

## How a dashboard request runs

1. The request carries a JWT. The `current_user` dependency loads the user and their store and sets the `TenantContext`.
2. The router calls a service. The service opens a transaction that first runs `SET LOCAL app.current_store_id = '<store id>'`, which activates row-level security for this store only.
3. The service validates input, writes data, adds audit entries and records domain events.
4. After the commit, events are published: a notification job is queued and the dashboard is updated over WebSocket.

## Domain events

Services raise events after a successful commit. Handlers queue jobs and push live updates, so modules don't call notification code directly.

| Event | Raised by | Handled by |
|---|---|---|
| `message.received` | conversations | Live inbox update; queue an agent run if the agent should answer |
| `message.sent` | conversations | Live inbox update |
| `order.created` | orders | Dashboard notification + email (SRS §4.11), live update |
| `order.updated` | orders | Live update |
| `order.status_changed` | orders | Customer update through the send service (template outside the 24-hour window), live update |
| `handoff.requested` | conversations | Dashboard notification + email, live update |
| `stock.low` | catalog | Dashboard notification |
| `whatsapp.connected`, `whatsapp.disconnected` | channels | Live update; a disconnection also notifies the owner |
| `message.skipped` | channels (send service) | Dashboard notification: the 24-hour window closed and no template applied |
| `subscription.expiring`, `subscription.expired` | stores (daily job) | Dashboard notification + email |
| `agent.disabled` | stores (daily job) | Dashboard notification + email when the grace period ends (SRS §4.12) |
