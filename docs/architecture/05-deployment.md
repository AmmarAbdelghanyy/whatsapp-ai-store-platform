# 05 · Deployment

## Deployment diagram

```mermaid
flowchart TB
    visitors(["Store owners and Meta webhooks"]) -->|"HTTPS, port 443"| caddy

    subgraph host["Application server: Docker Compose"]
        caddy["caddy<br/>TLS certificates + reverse proxy"]
        web["web<br/>built React files"]
        api["api<br/>FastAPI on Uvicorn"]
        worker["worker<br/>jobs + LangGraph agent"]
        pg[("postgres<br/>PostgreSQL 17 + pgvector<br/>persistent volume")]
    end

    subgraph gpu["GPU server, private network"]
        chat["vLLM<br/>chat model"]
        emb["vLLM<br/>embedding model"]
    end

    subgraph external["External services"]
        meta["WhatsApp<br/>Cloud API"]
        smtp["SMTP<br/>provider"]
    end

    caddy -->|"/"| web
    caddy -->|"/api, /webhooks, /ws"| api
    api --> pg
    worker --> pg
    worker --> chat
    worker --> emb
    worker -->|messages| meta
    worker -->|emails| smtp
```

- The worker sends all WhatsApp messages and emails, each WhatsApp message with its store's own connection token.
- In the MVP the API server never calls Meta: claim codes are checked against our own database. In production it calls Meta during Embedded Signup, to exchange the signup code for the store's token ([07 WhatsApp](07-whatsapp.md)).
- For the demo, the application server and the GPU server can be **one GPU machine** running everything in Docker Compose.
- The LLM server is never exposed to the internet. Only the worker talks to it, over a private network.
- `api` and `worker` are the same Docker image started with different commands.

## Environments

| Environment | What runs where |
|---|---|
| Local development | Docker Compose starts PostgreSQL with pgvector and Mailpit (catches emails). The API, worker and React dev server run directly on the developer's machine with auto-reload. The LLM runs in Ollama locally or on a shared GPU machine. A tunnel (cloudflared or ngrok) gives the local API a public HTTPS address for Meta's test number. Until the WhatsApp feasibility spike passes, and in automated tests, the simulator channel and a fake Graph API client stand in for WhatsApp. |
| Demo / production | One cloud server with Docker Compose (Caddy, web, api, worker, postgres) plus vLLM on a GPU, on the same machine or a separate one. For the demo, two pre-provisioned numbers in the team's Meta account: one already linked to a store, one waiting with a fresh claim code (SRS §4.1). |

Planned local commands, once the code exists:

```bash
docker compose up -d                       # PostgreSQL + pgvector, Mailpit
cd backend && uv run alembic upgrade head  # create or update the database schema
uv run uvicorn app.main:app --reload       # API server on http://localhost:8000
uv run python -m app.worker                # worker
cd frontend && npm run dev                 # dashboard on http://localhost:5173
```

## Operator commands

The MVP has no admin dashboard (SRS §3.3). A platform operator runs these on the server, with database access:

```bash
uv run python -m app.ops whatsapp add-number ...      # record a number set up in Meta
uv run python -m app.ops whatsapp issue-code ...      # one-time claim code for that number
uv run python -m app.ops subscription extend ...      # activate or extend a store's subscription
uv run python -m app.ops subscription show ...        # a store's subscription status
```

Every operator action is written to the store's audit log with actor `operator`.

## LLM serving

| | vLLM (deployment) | Ollama (development) |
|---|---|---|
| Hardware | NVIDIA GPU, Linux or WSL2 | Windows, macOS or Linux, GPU optional |
| Strength | High throughput: batches requests from many conversations | Easy setup, runs quantized models on a laptop |
| Tool calling | Started with `--enable-auto-tool-choice --tool-call-parser hermes` for Qwen models | Built in for Qwen models |
| API | OpenAI-compatible `/v1/chat/completions` and `/v1/embeddings` | Same |

The backend only knows `LLM_BASE_URL`, `LLM_MODEL`, `EMBEDDING_BASE_URL` and `EMBEDDING_MODEL`.

## Configuration

All settings come from environment variables. Locally they live in a `.env` file that is never committed. `.env.example` lists them with placeholder values.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Connection for the API and worker, using the restricted role that is subject to RLS |
| `MIGRATIONS_DATABASE_URL` | Connection for Alembic, using the owner role |
| `JWT_SECRET` | Signs dashboard login tokens. The app refuses to start outside development without one |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`, `REFRESH_COOKIE_SECURE` | Login token lifetimes and cookie setting |
| `TOKEN_ENCRYPTION_KEY` | Encrypts each connection's WhatsApp access token in the database |
| `WHATSAPP_APP_ID`, `WHATSAPP_APP_SECRET` | The team's Meta app; the secret verifies webhook signatures |
| `WHATSAPP_VERIFY_TOKEN` | Answers Meta's webhook verification request |
| `WHATSAPP_GRAPH_API_VERSION` | Graph API version for every Meta call |
| `CLAIM_CODE_TTL_HOURS`, `CLAIM_CODE_MAX_ATTEMPTS` | Claim code lifetime and wrong guesses allowed |
| `LLM_BASE_URL`, `LLM_MODEL` | Chat model server and model name |
| `AGENT_RUN_TIMEOUT_SECONDS`, `AGENT_MAX_TOOL_ITERATIONS`, `AGENT_MAX_CONCURRENT_RUNS` | Limits for each agent run, and for parallel runs across all stores (SRS §5.1) |
| `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` | Embedding model server and model name |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | Owner emails |
| `SUBSCRIPTION_GRACE_DAYS` | Length of the grace period after a subscription ends (7 days, SRS §4.12) |
| `PUBLIC_BASE_URL` | Public HTTPS address, used for links and webhook setup |

## Security checklist

- HTTPS everywhere. Caddy obtains and renews certificates.
- Every webhook's `X-Hub-Signature-256` header is checked against the app secret before anything else runs.
- Passwords are hashed with Argon2. Dashboard sessions use short-lived JWT access tokens with a refresh token in an HttpOnly cookie.
- WhatsApp tokens are stored per connection, encrypted at rest, and never sent to the dashboard or the LLM. Secrets are never logged.
- Claim codes are stored only as hashes, work once, expire, and lock after too many wrong guesses.
- The application database role cannot bypass row-level security.
- CORS allows only the dashboard's own address.
- Rate limits on login, claim-code attempts, webhooks and per-customer messages.

## Logs and monitoring

- Structured JSON logs carrying the request id, store id, conversation id and job id, so one customer message can be followed across the API and the worker.
- Business operations go to the `audit_logs` table (SRS §7.6). Routine searches are not logged.
- LLM latency and token counts are logged per run, so we can compare models and size the GPU.
- `/health/live` and `/health/ready` endpoints for Docker health checks.

## Scaling path

1. Run more `api` containers behind Caddy (they keep no state).
2. Run more `worker` containers. The per-conversation lock still keeps each conversation in order.
3. Use separate queues for agent runs and for emails and notifications, so a slow LLM never delays an email.
4. The LLM is the real bottleneck: vLLM batches concurrent requests. Next steps are a larger GPU, a second vLLM instance, or a smaller or more heavily quantized model.

## Backups

A daily `pg_dump` of the database, copied to storage outside the server. Because all state is in PostgreSQL, this one backup covers data, vectors, queued jobs and agent state.
