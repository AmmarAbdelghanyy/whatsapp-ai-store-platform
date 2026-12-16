# System architecture

**Status:** proposed, for team review
**Last updated:** 2026-12-16
**Based on:** [SRS v1.0](../SRS.md)

## The short version

We build a **modular monolith**: one Python (FastAPI) codebase split into clear business modules, deployed as two processes from the same code:

- an **API server** that serves the dashboard and receives WhatsApp webhooks, and
- a **worker** that runs the AI agent and all slow or retryable work in the background.

**PostgreSQL** is the only component that keeps state. It holds the business data, the RAG vectors (pgvector), the job queue and the agent's conversation state. The **LLM runs as its own server** (vLLM or Ollama) behind an OpenAI-compatible HTTP API and is shared by every store. **WhatsApp is plugged in through a channel adapter**, so the agent never depends on WhatsApp directly.

## System diagram

```mermaid
flowchart TB
    customer(["Customer<br/>WhatsApp app"])
    owner(["Store owner<br/>web browser"])
    wa["WhatsApp Business Cloud API<br/>Meta"]

    subgraph platform["Our platform"]
        proxy["Reverse proxy<br/>HTTPS"]
        spa["Dashboard<br/>React SPA"]
        api["API server<br/>FastAPI"]
        worker["Worker<br/>AI agent + background jobs"]
        db[("PostgreSQL + pgvector<br/>data · vectors · job queue · agent state")]
        llm["LLM server<br/>vLLM or Ollama<br/>chat model + embedding model"]
    end

    smtp["Email provider<br/>SMTP"]

    customer <-->|messages| wa
    wa -->|"webhook: new messages, delivery status"| proxy
    owner -->|HTTPS| proxy
    proxy -->|"static files"| spa
    proxy -->|"REST · WebSocket · webhook"| api
    api <--> db
    api -->|"jobs via the queue"| worker
    worker <--> db
    worker -->|"chat + embeddings"| llm
    worker -->|"send replies"| wa
    worker -->|"owner emails"| smtp
```

## Components

| Component | Technology | Responsibility |
|---|---|---|
| Dashboard | React + TypeScript (Vite) | Owner UI: onboarding, products and stock, orders, live chat and handoffs, policies and FAQ, store settings, sales statistics. |
| Reverse proxy | Caddy | HTTPS certificates (WhatsApp only calls HTTPS webhooks). Sends `/` to the dashboard files and `/api`, `/webhooks`, `/ws` to the API server. |
| API server | FastAPI on Uvicorn | Dashboard REST API and login. Receives the WhatsApp webhook: checks the signature, saves the message, queues work and answers `200` immediately. Pushes live events to the dashboard over WebSocket. Keeps no state of its own, so more copies can run behind the proxy. |
| Worker | Same Python code, worker entry point, Procrastinate job queue | Runs the LangGraph agent for each conversation, sends WhatsApp messages with retries, sends emails, builds embeddings, and runs scheduled checks (subscriptions, low stock). |
| Database | PostgreSQL 17 + pgvector | Business data with row-level security per store, RAG vectors, job queue tables, LangGraph checkpoints, and LISTEN/NOTIFY for live dashboard events. |
| LLM server | vLLM on a GPU (deployment) or Ollama (development) | Serves the chat model (Qwen is the candidate) and the embedding model through an OpenAI-compatible API. Shared by all stores and holds no store data. |
| WhatsApp Business Cloud API | Meta | Delivers customer messages to our webhook and sends our replies. |
| Email provider | Any SMTP service (Mailpit during development) | New-order, handoff and subscription emails to store owners. |

## Key decisions

| # | Decision | Why |
|---|---|---|
| 1 | **Modular monolith**, not microservices | A small team and one semester. Creating an order, reducing stock and writing the audit log must succeed or fail together, which one database transaction gives us for free. Module boundaries keep the option to split later. |
| 2 | **The agent runs in the worker, never inside the webhook request** | An LLM reply takes seconds. The webhook must answer quickly or Meta resends it. A queue also survives crashes and lets us retry. |
| 3 | **PostgreSQL for all state** (data, vectors, job queue, agent checkpoints) | One service to run, back up and secure. Store isolation (row-level security) covers the RAG vectors too. No Redis needed. |
| 4 | **Shared tables with a `store_id` column, PostgreSQL row-level security, and composite foreign keys** | Isolation is enforced by the database, not only by our code. If the current store is not set, queries return nothing instead of everything. |
| 5 | **The store is identified only by trusted sources**: the login token (dashboard) or the WhatsApp number that received the message (webhook) | Meets SRS §5.4: the LLM never decides which store's data it can see. |
| 6 | **The agent is just another client of the service layer** | Agent tools call the same services as the dashboard, so every business rule lives in one place. Tools have no `store_id` parameter and never run SQL. |
| 7 | **Write actions pass a confirmation gate** | The LLM can only *propose* an order, change or cancellation. Backend code executes it after the customer explicitly confirms, re-checking stock and prices first. |
| 8 | **Channel adapter interface** | WhatsApp is one adapter. A second "Playground" adapter lets owners and testers chat with the agent from the dashboard without WhatsApp. Meets SRS §6 and makes new channels a plug-in. |
| 9 | **LLM behind an OpenAI-compatible HTTP API** | Switching between vLLM and Ollama, or between candidate models, is a configuration change. |
| 10 | **Database for facts that change, RAG for text** | Prices, stock and orders are read only through database tools. RAG searches only policies, FAQs and store documents (SRS §5.3). |
| 11 | **One agent run per conversation at a time** | A per-conversation job lock plus a short wait means three quick messages get one coherent reply, and replies never overtake each other. |

## Alternatives we considered

- **Microservices** (separate services for catalog, orders, agent, WhatsApp): more deployment work and distributed transactions for order plus stock, with no benefit at our scale.
- **Calling the LLM inside the webhook request**: simple, but slow replies trigger Meta retries and duplicate answers, and a crash loses the message.
- **Redis with Celery or RQ for jobs**: a mature option, but it adds a service. Celery is also awkward with async code. A PostgreSQL-based queue gives us per-conversation locks and transactional enqueueing.
- **One database or schema per store**: stronger isolation, but migrations and connections multiply with every store. Row-level security gives database-enforced isolation with one schema.
- **A free-form agent that can call "create order" directly**: fewer moving parts, but it breaks the SRS rule that orders need explicit customer confirmation.

## Documents

| Document | What it covers |
|---|---|
| [01 Backend modules](01-backend-modules.md) | Modules, layers inside each module, dependency rules, domain events |
| [02 Message flows](02-message-flows.md) | Customer message to reply, order confirmation, order statuses, human handoff, failure handling |
| [03 AI agent](03-ai-agent.md) | LangGraph graph, tools, confirmation gate, guardrails, RAG, models, evaluation |
| [04 Data model](04-data-model.md) | Entity-relationship diagrams, tenant isolation, consistency rules |
| [05 Deployment](05-deployment.md) | Deployment diagram, environments, configuration, security, scaling |
| [06 File structure](06-file-structure.md) | Repository layout and where each kind of code goes |

## Open questions that affect the architecture

The SRS leaves these open. The documents use the default shown until the team decides.

| Question | Affects | Default used here |
|---|---|---|
| Which language(s) do customers write in? | Chat model choice, embedding model, prompts, guardrails | Multilingual models; decided after testing |
| When can a customer modify or cancel an order? | Order status rules | Modify while `placed`; cancel while `placed` or `processing` |
| How are shipping fees calculated? | Order totals, address fields | `shipping_fee` column on orders, flat fee per store to start |
| How do owners reply after WhatsApp's 24-hour window closes? | Handoff and live chat | Free text disabled; approved template message only |
| Will Meta approve Embedded Signup in time? | Onboarding | Manual fallback: owner enters phone number ID and access token |
| Who creates and extends subscriptions without billing or an admin panel? | Subscription lifecycle | A command-line script; grace period set in configuration |
| What GPU will host the model? | Model size, cost, latency | Decided after the model tests |
