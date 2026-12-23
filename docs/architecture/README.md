# System architecture

**Status:** proposed, for team review
**Last updated:** 2026-12-18
**Based on:** [SRS v1.1](../SRS.md)

## The short version

We build a **modular monolith**: one Python (FastAPI) codebase split into clear business modules, deployed as two processes from the same code:

- an **API server** that serves the dashboard and receives WhatsApp webhooks, and
- a **worker** that runs the AI agent and all slow or retryable work in the background.

**PostgreSQL** is the only component that keeps state. It holds the business data, the RAG vectors (pgvector), the job queue and the agent's conversation state. The **LLM runs as its own server** (vLLM or Ollama) behind an OpenAI-compatible HTTP API and is shared by every store. **WhatsApp is plugged in through a channel adapter**, so the agent never depends on WhatsApp directly. In the MVP, WhatsApp numbers belong to the team's Meta account and are linked to stores with one-time **claim codes**. Meta's Embedded Signup replaces that in production without changing the data model ([07 WhatsApp](07-whatsapp.md)).

## System diagram

```mermaid
flowchart TB
    customer(["Customer<br/>WhatsApp app"])
    owner(["Store owner<br/>web browser"])
    operator(["Platform operator<br/>team member"])
    wa["WhatsApp Business Cloud API<br/>Meta"]

    subgraph platform["Our platform"]
        proxy["Reverse proxy<br/>HTTPS"]
        spa["Dashboard<br/>React SPA"]
        api["API server<br/>FastAPI"]
        worker["Worker<br/>AI agent + background jobs"]
        ops["Operator commands<br/>numbers · claim codes · subscriptions"]
        db[("PostgreSQL + pgvector<br/>data · vectors · job queue · agent state")]
        llm["LLM server<br/>vLLM or Ollama<br/>chat model + embedding model"]
    end

    smtp["Email provider<br/>SMTP"]

    customer <-->|messages| wa
    wa -->|"webhook: new messages, delivery status"| proxy
    owner -->|HTTPS| proxy
    operator -->|"command line on the server"| ops
    proxy -->|"static files"| spa
    proxy -->|"REST · WebSocket · webhook"| api
    api <--> db
    ops <--> db
    api -->|"jobs via the queue"| worker
    worker <--> db
    worker -->|"chat + embeddings"| llm
    worker -->|"send replies with each number's own token"| wa
    worker -->|"owner emails"| smtp
```

## Components

| Component | Technology | Responsibility |
|---|---|---|
| Dashboard | React + TypeScript (Vite) | Owner UI: onboarding and Connect WhatsApp, products and stock, shipping zones, orders, live chat and handoffs, policies and FAQ, store settings, sales statistics. |
| Reverse proxy | Caddy | HTTPS certificates (WhatsApp only calls HTTPS webhooks). Sends `/` to the dashboard files and `/api`, `/webhooks`, `/ws` to the API server. |
| API server | FastAPI on Uvicorn | Dashboard REST API and login. Receives the WhatsApp webhook: checks the signature, finds the store from the receiving number, saves the message, queues work and answers `200` immediately. Pushes live events to the dashboard over WebSocket. Keeps no state of its own, so more copies can run behind the proxy. |
| Worker | Same Python code, worker entry point, Procrastinate job queue | Runs the LangGraph agent for each conversation, sends WhatsApp messages through one send service that applies the 24-hour window rules, sends emails, builds embeddings, and runs scheduled checks (subscriptions, low stock, template approvals). |
| Operator commands | Same Python code, `python -m app.ops` | What the platform operator does without an admin dashboard (SRS §3.3): record WhatsApp numbers, issue claim codes, activate and extend subscriptions. |
| Database | PostgreSQL 17 + pgvector | Business data with row-level security per store, RAG vectors, job queue tables, LangGraph checkpoints, and LISTEN/NOTIFY for live dashboard events. |
| LLM server | vLLM on a GPU (deployment) or Ollama (development) | Serves the chat model (chosen by benchmark, Qwen is a candidate) and the embedding model through an OpenAI-compatible API. Shared by all stores and holds no store data. |
| WhatsApp Business Cloud API | Meta | Delivers every number's customer messages to our one webhook and sends our replies. |
| Email provider | Any SMTP service (Mailpit during development) | New-order, handoff and subscription emails to store owners. |

## Key decisions

| # | Decision | Why |
|---|---|---|
| 1 | **Modular monolith**, not microservices | A small team and one semester. Creating an order, reducing stock and writing the audit log must succeed or fail together, which one database transaction gives us for free. Module boundaries keep the option to split later. |
| 2 | **The agent runs in the worker, never inside the webhook request** | An LLM reply takes seconds. The webhook must answer quickly or Meta resends it. A queue also survives crashes and lets us retry. |
| 3 | **PostgreSQL for all state** (data, vectors, job queue, agent checkpoints) | One service to run, back up and secure. Store isolation (row-level security) covers the RAG vectors too. No Redis needed. |
| 4 | **Shared tables with a `store_id` column, PostgreSQL row-level security, and composite foreign keys** | Isolation is enforced by the database, not only by our code. If the current store is not set, queries return nothing instead of everything. |
| 5 | **The store is identified only by trusted sources**: the login token (dashboard) or the `phone_number_id` of the number that received the message (webhook) | Meets SRS §5.4: the LLM never decides which store's data it can see. |
| 6 | **The agent is just another client of the service layer** | Agent tools call the same services as the dashboard, so every business rule lives in one place. Tools have no `store_id` parameter and never run SQL. |
| 7 | **Write actions pass a confirmation gate** | The LLM can only *propose* an order, change or cancellation. Backend code executes it after the customer explicitly confirms, re-checking stock and prices and decrementing stock in the same transaction. |
| 8 | **Channel adapter interface** | WhatsApp is one adapter. A second "simulator" adapter lets owners and testers chat with the agent from the dashboard without WhatsApp. Meets SRS §6.7 and makes new channels a plug-in. |
| 9 | **LLM behind an OpenAI-compatible HTTP API** | Switching between vLLM and Ollama, or between candidate models, is a configuration change (SRS §5.1). |
| 10 | **Database for facts that change, RAG for text** | Prices, stock, shipping fees and orders are read only through database tools. RAG searches only policies, FAQs and store documents (SRS §5.3). |
| 11 | **One agent run per conversation at a time** | A per-conversation job lock plus a short wait means three quick messages get one coherent reply, and replies never overtake each other. Different conversations run in parallel up to a global limit. |
| 12 | **Claim codes in the MVP, Embedded Signup later, one `whatsapp_connections` table for both** | Embedded Signup needs Meta Tech Provider approval, which the demo must not depend on (SRS §6.1). Tokens are stored per connection, so production needs no redesign (SRS §6.4). |
| 13 | **One send service for every outgoing WhatsApp message** | The 24-hour window and template rules live in one place for agent replies, owner replies and order updates (SRS §6.5). |
| 14 | **Shipping fees and totals are computed by the backend** from the store's shipping zones | The LLM never does price arithmetic and quotes only backend figures (SRS §4.6.5). |

## Alternatives we considered

- **Microservices** (separate services for catalog, orders, agent, WhatsApp): more deployment work and distributed transactions for order plus stock, with no benefit at our scale.
- **Calling the LLM inside the webhook request**: simple, but slow replies trigger Meta retries and duplicate answers, and a crash loses the message.
- **Redis with Celery or RQ for jobs**: a mature option, but it adds a service. Celery is also awkward with async code. A PostgreSQL-based queue gives us per-conversation locks and transactional enqueueing.
- **One database or schema per store**: stronger isolation, but migrations and connections multiply with every store. Row-level security gives database-enforced isolation with one schema.
- **A free-form agent that can call "create order" directly**: fewer moving parts, but it breaks the SRS rule that orders need explicit customer confirmation.
- **Embedded Signup from day one**: the clean production flow, but blocked on Meta approvals outside the team's control.
- **One global WhatsApp token in configuration**: simpler for the MVP's shared numbers, but every Embedded Signup store has its own token, so it would need a redesign later.

## Documents

| Document | What it covers |
|---|---|
| [01 Backend modules](01-backend-modules.md) | Modules, layers inside each module, dependency rules, domain events |
| [02 Message flows](02-message-flows.md) | Customer message to reply, order confirmation, order lifecycle, human handoff, failure handling |
| [03 AI agent](03-ai-agent.md) | LangGraph graph, tools, confirmation gate, guardrails, RAG, language, model selection, evaluation |
| [04 Data model](04-data-model.md) | Entity-relationship diagrams, tenant isolation, consistency rules |
| [05 Deployment](05-deployment.md) | Deployment diagram, environments, configuration, security, scaling |
| [06 File structure](06-file-structure.md) | Repository layout and where each kind of code goes |
| [07 WhatsApp](07-whatsapp.md) | Claim-code linking, Embedded Signup, webhook, send service, 24-hour window, templates, feasibility spike |

## Decided in SRS v1.1

Questions that version 1.0 left open, which these documents had covered with defaults:

| Question | SRS v1.1 decision |
|---|---|
| Which language do customers write in? | Egyptian Arabic in Arabic script first. The agent also understands Modern Standard Arabic, Franco-Arabic and English product terms, and replies in the customer's language (§4.3). |
| When can a customer modify or cancel an order? | Only while it is `NEW`. After that, change requests go to a human (§4.6.1). |
| How are shipping fees calculated? | Shipping zones per governorate, a default fee for unlisted areas, and an optional free-shipping threshold (§4.6.5). |
| What happens after WhatsApp's 24-hour window closes? | Order updates use approved utility templates. Anything else is skipped and the owner is told (§6.5). |
| What if Embedded Signup isn't approved in time? | The MVP doesn't use it: the team's own numbers are linked with claim codes (§6.2). |
| Who creates and extends subscriptions? | A platform operator, manually, with a 7-day grace period after expiry (§3.3, §4.12). There's no automatic free trial. |
| When is stock reduced? | When the confirmed order is created, not while the customer decides. It is restored when an order is cancelled or rejected (§4.6.3). |

## Still open

From SRS v1.1 §12.3. The documents use the default shown until the team decides.

| Question | Affects | Default used here |
|---|---|---|
| Final chat model and size, and the response-time targets | GPU, latency, prompts | Benchmark 2–3 candidates on the golden test set; pick the smallest that passes |
| Embedding model for RAG | Vector size in the schema | A multilingual model with 1024 dimensions (bge-m3 or Qwen3-Embedding-0.6B) |
| Exact wording of the Arabic utility templates | Order updates outside the 24-hour window | Drafts in [07 WhatsApp](07-whatsapp.md#utility-templates) |
| Subscription pricing, and whether the grace period stays 7 days in production | Subscriptions | 7 days, set in configuration |
