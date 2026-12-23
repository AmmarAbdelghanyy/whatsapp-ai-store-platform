# Project progress

**Project:** AI-powered multi-tenant platform for WhatsApp-based clothing stores. An AI agent answers customers in Egyptian Arabic, checks prices and stock, and takes cash-on-delivery orders. The store owner manages everything from a web dashboard.

**Last updated:** 23 December 2026

**Where the work is:** the finished steps build on each other, and the most recent branch, [`feature/catalog`](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/tree/feature/catalog), contains the requirements, the architecture and all the code so far. The links on this page open that branch. The graduation book is on its own branch. Each step has a pull request that is waiting for team review, so none of it has been merged into `main` yet.

## Finished steps

| Step | SRS milestone | Summary | Review |
|---|---|---|---|
| [Requirements](#requirements) | – | Software Requirements Specification, version 1.1 | [Pull request 1](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/1) |
| [System architecture](#system-architecture) | – | System design in 8 documents with 17 diagrams | [Pull request 1](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/1) |
| [Backend foundation and database](#backend-foundation-and-database) | 2 | Runnable backend and the full database of 23 tables | [Pull request 2](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/2) |
| [Login and store separation](#login-and-store-separation) | 3 | Owner accounts, and each store sees only its own data | [Pull request 3](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/3) |
| [Store, products and shipping](#store-products-and-shipping) | 4 | Store settings, products, stock, shipping zones and fees | [Pull request 4](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/4) |
| [Graduation book](#graduation-book) | – | Chapters One to Three and the references | [Pull request 5](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/pull/5) |

The backend has 308 automated tests, and all of them passed on the current version of `feature/catalog`.

## Details of each step

### Requirements

The SRS defines what the system must do, what is in the first version (MVP), and the 13 milestones we follow. Version 1.1 added the conversation language, the order lifecycle, shipping fees, and how WhatsApp numbers are linked to stores.

- [Full SRS v1.1](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/SRS.md)
- [MVP scope](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/SRS.md#9-mvp-scope)
- [Milestones](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/SRS.md#11-development-strategy)
- [Required tests](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/SRS.md#111-required-tests)

### System architecture

One FastAPI codebase runs as an API server and a background worker, with PostgreSQL holding all the data. The AI agent can read prices and stock only through our backend code, and an order is created only after the customer confirms it.

- [Overview, system diagram and key decisions](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/README.md)
- [Backend modules](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/01-backend-modules.md)
- [Message flows, from customer message to order](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/02-message-flows.md)
- [AI agent design](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/03-ai-agent.md)
- [Data model and database diagrams](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/04-data-model.md)
- [Deployment](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/05-deployment.md)
- [File structure](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/06-file-structure.md)
- [WhatsApp integration](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/07-whatsapp.md)

### Backend foundation and database

- The complete database schema: stores, products, customers, orders, conversations, WhatsApp connections, subscriptions and more.
- PostgreSQL itself blocks one store from reading another store's data (row-level security on 16 tables), even if the application code has a bug.
- The database also rejects negative stock, wrong order totals, invalid order statuses and duplicate orders.

Where to look:

- [Database tables and rules explained](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#database)
- [Database schema code](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/migrations/versions/0001_initial_schema.py)
- [Store separation tests](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_tenant_isolation.py)

### Login and store separation

- Owners can sign up, log in, log out and create their one store.
- Every request is limited to the logged-in owner's store, which is looked up in the database and never taken from the request.
- The platform operator activates and extends subscriptions with commands. After a subscription ends there is a 7-day grace period.

Where to look:

- [How login works](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#how-login-works)
- [Login code](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/tree/feature/catalog/backend/app/modules/identity)
- [Subscription and operator commands](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#operator-commands)
- [Login tests](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_auth_api.py) and [store separation tests through the API](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_request_isolation.py)

### Store, products and shipping

- Store settings, including working hours, shipping fees and the AI agent switch. The agent can be switched on only when the store has a connected WhatsApp number.
- Products with variants such as size and colour, each with its own stock and optional price. Every stock change is recorded.
- Shipping zones for Egypt's 27 governorates. The backend calculates the fee and the total, including free shipping above a chosen amount.

Where to look:

- [Products, variants and stock](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#products-variants-and-stock)
- [Shipping zones and fees](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#shipping-zones-and-fees)
- Code: [store settings](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/tree/feature/catalog/backend/app/modules/stores), [products](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/tree/feature/catalog/backend/app/modules/catalog), [shipping](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/tree/feature/catalog/backend/app/modules/shipping)
- Tests: [products](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_catalog_api.py), [stock](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_stock_api.py), [shipping](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/tests/integration/test_shipping_api.py)

### Graduation book

Chapter One (Introduction), Chapter Two (Literature Review), Chapter Three (System Requirements) and the references, checked against SRS v1.1.

- [Read the book (PDF)](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/docs/graduation-book/docs/GradProject_Book.pdf)

## All milestones

| # | Milestone | Status |
|---|---|---|
| 1 | WhatsApp feasibility spike | Not done yet: the team does it in Meta's dashboard ([checklist](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/docs/architecture/07-whatsapp.md#feasibility-spike-srs-milestone-1)) |
| 2 | Backend foundation and database design | Finished, in review |
| 3 | Authentication and tenant isolation | Finished, in review |
| 4 | Store, product and shipping-zone management | Finished, in review |
| 5 | Inventory and order management | Next |
| 6 | WhatsApp integration | Not started |
| 7 | Local LLM deployment and benchmarking | Not started |
| 8 | LangGraph agent | Not started |
| 9 | Policy and FAQ retrieval (RAG) | Not started |
| 10 | Guardrails and price validation | Not started |
| 11 | Human handoff and live chat | Not started |
| 12 | React dashboard | Not started |
| 13 | Integration testing and deployment | Not started |

## Running the project

The setup commands are in the [backend guide](https://github.com/AmmarAbdelghanyy/whatsapp-ai-store-platform/blob/feature/catalog/backend/README.md#first-time-setup). Once the server is running, `http://localhost:8000/docs` lists every API endpoint and lets you try it.
