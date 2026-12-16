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

- The worker sends all WhatsApp messages and emails. The API server calls Meta only during Embedded Signup, to connect a store's number.
- For the demo, the application server and the GPU server can be **one GPU machine** running everything in Docker Compose.
- The LLM server is never exposed to the internet. Only the worker talks to it, over a private network.
- `api` and `worker` are the same Docker image started with different commands.

## Environments

| Environment | What runs where |
|---|---|
| Local development | Docker Compose starts PostgreSQL with pgvector and Mailpit (catches emails). The API, worker and React dev server run directly on the developer's machine with auto-reload. The LLM runs in Ollama locally or on a shared GPU machine. A tunnel (cloudflared or ngrok) gives the local API a public HTTPS address for Meta's test number. |
| Demo / production | One cloud server with Docker Compose (Caddy, web, api, worker, postgres) plus vLLM on a GPU, on the same machine or a separate one. |

Planned local commands, once the code exists:

```bash
docker compose up -d                       # PostgreSQL + pgvector, Mailpit
cd backend && uv run alembic upgrade head  # create or update the database schema
uv run uvicorn app.main:app --reload       # API server on http://localhost:8000
uv run python -m app.worker                # worker
cd frontend && npm run dev                 # dashboard on http://localhost:5173
```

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
| `TOKEN_ENCRYPTION_KEY` | Encrypts each store's WhatsApp access token in the database |
| `WHATSAPP_APP_ID`, `WHATSAPP_APP_SECRET` | Meta app; the secret verifies webhook signatures |
| `WHATSAPP_VERIFY_TOKEN` | Answers Meta's webhook verification request |
| `LLM_BASE_URL`, `LLM_MODEL` | Chat model server and model name |
| `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` | Embedding model server and model name |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | Owner emails |
| `TRIAL_DAYS`, `SUBSCRIPTION_GRACE_DAYS` | Free trial for new stores, and the grace period after a subscription ends |
| `PUBLIC_BASE_URL` | Public HTTPS address, used for links and webhook setup |

## Security checklist

- HTTPS everywhere. Caddy obtains and renews certificates.
- Every webhook's `X-Hub-Signature-256` header is checked against the app secret before anything else runs.
- Passwords are hashed with Argon2. Dashboard sessions use short-lived JWT access tokens with a refresh token in an HttpOnly cookie.
- Store WhatsApp tokens are encrypted at rest. Secrets are never logged.
- The application database role cannot bypass row-level security.
- CORS allows only the dashboard's own address.
- Rate limits on login, webhooks and per-customer messages.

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
