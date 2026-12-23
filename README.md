# AI-Powered Multi-Tenant SaaS Platform for WhatsApp-Based Stores
**[Project progress](PROGRESS.md)**: the finished steps, a summary of each, and links to the work.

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

## Documentation

- [Software Requirements Specification](docs/SRS.md)
