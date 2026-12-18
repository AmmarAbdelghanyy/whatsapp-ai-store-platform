# AI-Powered Multi-Tenant SaaS Platform for WhatsApp-Based Stores

**Document:** Software Requirements Specification (SRS)
**Version:** 1.1
**Project Type:** Graduation Project
**Initial Target Market:** Clothing Stores
**Date:** 17 December 2026

## Revision History

| Version | Date | Changes |
|---|---|---|
| 1.0 | December 2026 | Initial requirements. |
| 1.1 | 17 December 2026 | Specified conversation language (Egyptian Arabic); defined order lifecycle, stock decrement timing, and shipping-fee calculation; split WhatsApp onboarding into MVP claim-code linking of pre-provisioned numbers and production Embedded Signup; defined the WhatsApp connection data model so Embedded Signup can be added later without redesign; added WhatsApp 24-hour window and template-message handling; added local-LLM selection benchmarks and concurrency requirements; defined handoff workflow, subscription grace period, and sales-statistics definitions; added risks, assumptions, and acceptance tests. |

---

# 1. Project Overview

The project aims to develop a multi-tenant SaaS platform that enables small businesses to automate customer communication and order management through WhatsApp using AI-powered agents.

Each store owner can register, create a store profile, add products and inventory, connect a WhatsApp Business number, and activate an AI agent. In the MVP, WhatsApp numbers are pre-provisioned by the platform team and linked to a store with a one-time activation (claim) code; in the production phase, each store owner will connect their own number self-service through Meta Embedded Signup (see Section 6).

The AI agent acts as a virtual sales assistant capable of answering customer inquiries, recommending products, checking availability, and creating orders. The agent's primary conversation language is Egyptian Arabic (see Section 4.3).

The platform will initially target clothing stores, with an architecture designed to support different types of businesses in the future.

# 2. Project Objectives

- Automate repetitive customer inquiries.
- Improve customer response time and availability.
- Help customers discover and compare products.
- Automate order creation and basic order management.
- Reduce manual workload for small business owners.
- Provide a centralized dashboard for managing store operations.
- Build a scalable multi-tenant architecture.
- Explore the integration of locally hosted Large Language Models with business applications.

# 3. System Users

## 3.1 Store Owner

Each registered account belongs to one store.

The owner can:
- Create and configure a store.
- Manage products and inventory.
- Connect a WhatsApp Business number (MVP: link a pre-provisioned number with a claim code; production: Embedded Signup).
- Activate or deactivate the AI agent.
- Monitor and manage orders.
- View customer conversations.
- Intervene in conversations when necessary.
- Manage store information, shipping zones, and policies.

Employee accounts and multiple stores per owner are outside the MVP.

## 3.2 Customer

Customers interact with the store through WhatsApp.

They do not need to register or create an account.

They can:
- Ask questions about products.
- Search for products.
- Compare available products.
- Check product availability.
- Place orders.
- Modify eligible existing orders.
- Cancel eligible orders.
- Request assistance from a human.

## 3.3 Platform Operator

In the MVP there is no platform administrator dashboard. A platform operator (a member of the project team) provisions WhatsApp numbers in Meta, issues claim codes, and manually activates or extends subscriptions through internal tooling or direct database/configuration access. These actions are outside the store-owner dashboard.

# 4. Functional Requirements

## 4.1 Store Onboarding

The platform shall allow store owners to:

1. Create an account.
2. Register their store information.
3. Add products and inventory.
4. Link a WhatsApp Business number.
5. Activate their AI agent.

Store setup is self-service. WhatsApp linking differs by phase:

- **MVP:** The platform team pre-provisions WhatsApp numbers under the team's Meta app and WhatsApp Business account. The owner opens the "Connect WhatsApp" screen, enters the assigned number and its one-time claim code, and the backend validates the code and assigns the number exclusively to that store. The connection status becomes Connected and the agent can be activated.
- **Production phase:** The claim-code screen is replaced by Meta Embedded Signup, allowing each owner to connect their own WhatsApp Business number self-service. Everything after number assignment (webhook routing, sending, conversations, orders) remains unchanged (see Sections 6.3 and 6.4).

For the graduation demo, two pre-provisioned numbers will be used: one already linked to an existing store, and one left unassigned with a fresh claim code so that complete signup and linking can be demonstrated live, while the first store proves multi-tenant isolation.

## 4.2 Product Management

The store owner shall be able to:

- Add, edit, and delete products.
- Manage product information.
- Manage product variants such as sizes and colors.
- Set product prices.
- Manage available stock quantities per variant.

The system shall provide the AI agent with access to accurate product information and availability. Stock is tracked per product variant.

## 4.3 Conversation Language

- The agent's primary language is **Egyptian Arabic written in Arabic script**.
- The agent must also understand Modern Standard Arabic, Franco-Arabic (Arabizi), and English product terms commonly mixed into Egyptian conversation.
- The agent replies in the language the customer is using; if unclear, it defaults to Egyptian Arabic.
- Language behaviour is achieved through the system prompt and few-shot examples; fine-tuning is not part of the MVP.
- Deterministic normalisation is handled in code, not by the model: Arabic-Indic digits are converted to Western digits, and phone numbers and addresses are validated by backend rules.
- A golden test set of 100–200 representative conversations (dialect variants of the supported intents) is maintained to measure intent accuracy, tool-call accuracy, and invented prices. The target for invented prices is zero, since prices may only come from backend tools.

## 4.4 AI Customer Support

The AI agent shall answer customer inquiries using store-specific information.

Supported topics include:
- Store working hours.
- Shipping policies and fees.
- Return and exchange policies.
- Frequently asked questions.
- General store information.

The agent must not invent policies or make unsupported claims. If the required information is not available, the agent shall say so and offer human handoff.

## 4.5 AI Product Assistant

The agent shall be capable of:

- Searching for products based on customer requests.
- Recommending relevant products.
- Comparing available products.
- Answering questions about product specifications.
- Checking current prices and stock availability.

Product prices and inventory must be retrieved from the database through backend tools rather than generated by the language model.

## 4.6 Order Management

### 4.6.1 Order Lifecycle

Every order has exactly one status:

| Status | Meaning | Set by |
|---|---|---|
| NEW | Created after customer confirmation; awaiting owner confirmation. | System |
| CONFIRMED | Owner accepted the order and is preparing it. | Owner |
| SHIPPED | Order handed to delivery. | Owner |
| DELIVERED | Customer received the order and paid (COD). | Owner |
| CANCELLED | Cancelled before shipping. | Customer (while NEW) or owner |
| REJECTED | Owner refused the order while NEW (e.g., cannot fulfil). | Owner |

Allowed transitions: NEW → CONFIRMED → SHIPPED → DELIVERED; NEW → CANCELLED; NEW → REJECTED; CONFIRMED → CANCELLED (owner only). DELIVERED, CANCELLED, and REJECTED are terminal.

Customer modification and cancellation are allowed only while the order is NEW. After CONFIRMED, customer change requests go to human handoff. After SHIPPED, no changes are possible.

### 4.6.2 Create Orders

- Collect customer and delivery information (name, phone, address, governorate).
- Identify requested products, variants, and quantities.
- Verify product availability.
- Calculate the order total in the backend: subtotal + shipping fee (Section 4.6.5). The language model never performs price arithmetic.
- Present the order summary, including items, quantities, unit prices, shipping fee, total, and Cash on Delivery.
- Obtain explicit customer confirmation.
- Create the order only after confirmation.

### 4.6.3 Stock Handling

- Stock is **not** reserved or decremented while the customer is still deciding or reviewing the summary.
- At order creation (immediately after customer confirmation), availability is re-checked and stock is decremented atomically inside a database transaction, using a conditional update that succeeds only if sufficient stock remains. If any item cannot be fulfilled, no partial order is created and the customer is informed.
- Stock is restored when an order is CANCELLED or REJECTED.
- Order items store a snapshot of the unit price at order time, so later price changes do not alter existing orders.

### 4.6.4 Modify and Cancel Orders

- While NEW, the customer may change variants, quantities, or delivery details. The system re-verifies inventory, adjusts stock by the difference inside a transaction, recalculates totals, and obtains customer confirmation before applying changes.
- While NEW, the customer may cancel; stock is restored.
- Duplicate protection: each checkout carries an idempotency key, and incoming WhatsApp messages are deduplicated by message ID, so double confirmation or webhook retries cannot create duplicate orders or double-decrement stock.

### 4.6.5 Shipping Fees

- Each store configures shipping zones: governorate (or area), delivery fee, and estimated delivery time, plus a default fee for unlisted areas and an optional free-shipping threshold.
- The backend determines the fee from the delivery governorate and computes the total. The agent quotes only backend-computed figures.
- If the store does not deliver to the customer's area and no default fee is configured, the agent shall not create the order and shall offer human handoff.

### 4.6.6 Payment Method

Cash on Delivery (COD) is the only supported payment method in the MVP. Online payment integration is deferred.

## 4.7 Returns and Exchanges

Automated return and exchange processing is excluded from the MVP.

The agent can explain the store's policies, but requests to execute returns or exchanges must be transferred to the store owner through human handoff.

## 4.8 Human Handoff

Human handoff is a mandatory feature.

It shall occur when:
- The customer explicitly requests a human.
- The agent cannot understand the request after a limited number of clarification attempts (default: two).
- The request requires human judgment or an action outside the agent's permissions, including executing returns/exchanges and modifying or cancelling orders that are no longer NEW.

Workflow:
- Each conversation has an AI-paused flag. When handoff starts, the flag is set, the AI stops responding, and the owner is notified (dashboard and email).
- The owner replies to the customer from the dashboard; outgoing owner messages pass through the same WhatsApp send service and 24-hour window rules as agent messages (Section 6.5).
- The dashboard shows new handoffs and incoming customer messages in near real time.
- The owner can return control to the AI agent at any time, which clears the AI-paused flag. The agent resumes with the conversation history as context.

## 4.9 Customer Management

The platform shall maintain customer records for each store.

Customer information includes:
- WhatsApp phone number as the primary identifier.
- Customer name.
- Delivery addresses.
- Order history.
- Transactional-message opt-in recorded at order placement (Section 6.5).

Customer records must be isolated between stores: the same phone number in two stores is two separate customer records.

Long-term preference learning and AI memory are deferred.

## 4.10 Store Dashboard

Each store owner shall have access to a dashboard containing:

**Order Management**
- View new and previous orders, filtered by status.
- View order details.
- Confirm, ship, deliver, cancel, or reject orders according to the lifecycle in Section 4.6.1.

**Conversation Management**
- View customer conversations.
- Reply to customers.
- Handle human handoffs, including returning control to the AI.
- See whether the 24-hour WhatsApp window is open for each conversation.

**Product and Inventory Management**
- Manage products and variants.
- Update stock quantities.
- Monitor availability and low-stock items.

**Store Configuration**
- Edit store information and working hours.
- Configure shipping zones and fees.
- Configure shipping and return policies and FAQs (these feed the RAG index; edits trigger re-indexing, Section 5.3).
- Connect WhatsApp (claim code in MVP) and view connection status.
- Activate or deactivate the AI agent.

**Sales Statistics**
- Total sales: sum of totals of DELIVERED orders only (COD revenue actually collected).
- Number of orders by status, including new and completed (delivered).
- Best-selling products by delivered quantity.

AI-specific performance analytics are deferred.

## 4.11 Notifications

The system shall provide notifications through the dashboard and email where appropriate.

| Event | Dashboard | Email |
|---|---|---|
| New order | Yes | Yes |
| Human handoff | Yes | Yes |
| Low stock | Yes | No |
| Subscription nearing expiry | Yes | Yes |
| Subscription expired | Yes | Yes |

## 4.12 Subscription Lifecycle

The platform is intended to follow a monthly/yearly subscription model. In the MVP, subscriptions are activated and extended manually by the platform operator; there is no payment gateway or automated billing.

- The owner is warned before expiry (dashboard and email).
- On expiry, the store enters a **7-day grace period** during which the AI agent remains active.
- After the grace period, the agent is disabled: incoming customer messages receive no AI reply, and the owner is notified.
- The owner retains access to the dashboard and existing data at all times.
- Reactivation by the operator restores the agent without data loss.

# 5. AI Agent Architecture

## 5.1 Language Model

The project will use a locally hosted open-weight LLM instead of relying on hosted LLM APIs such as OpenAI or Gemini.

Qwen is a candidate model family, but the final model and size will be selected by benchmarking 2–3 candidates on the golden test set (Section 4.3), measuring:
- Egyptian Arabic understanding and reply quality.
- Tool-call validity (correct tool, valid arguments).
- Response latency (p50/p95) on the available hardware.
- Behaviour under concurrent conversations from multiple stores.

The smallest model that passes the agreed quality thresholds is selected; quantisation may be used if GPU memory is limited. The model sits behind a configuration/interface boundary so it can be swapped without code changes. Ollama is used for local development; vLLM is used for deployment where concurrent requests from multiple stores must be served efficiently.

A single shared model infrastructure will serve all stores. Each store will have isolated business data and conversation context; no store's data or context may leak into another store's conversation.

Concurrency requirements:
- Webhooks are acknowledged quickly and messages are processed asynchronously through a queue.
- Messages within one conversation are processed in order; different conversations may proceed in parallel up to a global concurrency limit.
- Each agent run has a timeout and a maximum number of tool iterations. On timeout or repeated failure, the customer receives a polite fallback message and the conversation is offered for human handoff.
- Conversation context sent to the model is kept compact (recent messages plus structured state), not the full history.

## 5.2 Agent Orchestration

LangGraph will be used to manage agent workflows and interactions.

The agent will use controlled backend tools to perform business operations. Tools are an explicit allowlist, each scoped to the current store by trusted backend code:

- Product search.
- Product availability and price checking.
- Shipping-fee and order-total calculation.
- Order creation, modification, and cancellation (subject to Section 4.6 rules).
- Customer information retrieval.
- Human handoff.

## 5.3 Data Access: RAG + Database

The system will combine structured database queries with Retrieval-Augmented Generation.

**PostgreSQL – Structured Data**

Used for:
- Stores and owners.
- Products, variants, prices, and inventory.
- Shipping zones.
- Customers.
- Orders and order items.
- Conversations and messages.
- WhatsApp connections and claim codes (Section 6.4).
- Subscriptions.

**RAG – Unstructured Knowledge**

Used for:
- FAQs.
- Shipping policies.
- Return policies.
- Store-specific documents.
- Other textual business information.

RAG must not be used as the source of truth for volatile information such as current prices or stock quantities.

Implementation decisions:
- Vector storage uses pgvector inside PostgreSQL, avoiding a separate vector database in the MVP. The embedding model is selected during implementation and recorded in configuration.
- RAG documents are partitioned by store; retrieval for a conversation only searches that store's documents.
- When an owner edits policies or FAQs, the affected documents are re-indexed automatically so the agent never answers from stale text.

## 5.4 Guardrails and Security

The AI system must include multiple layers of protection.

**Input Guardrails**
- Detect prompt injection attempts.
- Identify malicious or out-of-scope requests.
- Validate incoming information.

**Output Guardrails**
- Prevent unsupported claims.
- Reduce hallucinations.
- Prevent unauthorized promises or commitments.
- Validate prices: any price appearing in an agent reply must match a price returned by a backend tool in the same interaction; otherwise the reply is blocked and regenerated or replaced with a safe fallback.

**Tool Guardrails**
- Restrict the agent to explicitly authorized tools.
- Validate tool arguments.
- Enforce permissions and business rules.

**Backend Validation**
- Verify stock before creating orders.
- Verify prices using database records.
- Validate order status before modifications or cancellations.
- Require customer confirmation before order creation and modification.
- Enforce tenant isolation.

The LLM must never execute arbitrary SQL or independently determine which tenant's data it can access.

Tenant identification and authorization must be handled by trusted backend components: for WhatsApp traffic, the store is resolved from the receiving number's phone_number_id; for dashboard traffic, from the authenticated owner.

## 5.5 Conversation State

LangGraph will manage agent workflow state.

PostgreSQL will persist relevant conversation history and application state, including the AI-paused (handoff) flag and the timestamp of the last customer message (needed for the WhatsApp 24-hour window, Section 6.5).

The agent must maintain sufficient context to handle multi-step customer interactions, such as collecting order details across several messages.

# 6. WhatsApp Integration

The project will use the official WhatsApp Business Cloud API.

## 6.1 Development Stages

1. Begin with Meta's test number; prove sending and receiving.
2. Configure webhooks; prove incoming messages reach the backend.
3. Connect incoming messages to the agent with a fixed auto-reply, then with the AI agent.
4. Connect real pre-provisioned numbers under the team's Meta app (MVP onboarding, Section 6.2) and test with two numbers assigned to two stores.
5. Production phase: implement Embedded Signup for self-service onboarding of store owners' own numbers (Section 6.3).

Connecting numbers owned by the team under the team's own Meta app does not require Meta App Review or Tech Provider approval. Embedded Signup, where outside businesses connect their own numbers through the platform, does require Meta Tech Provider status, business verification, and App Review, and is therefore a production-phase item, not an MVP dependency. The team may start that approval process in parallel, but the MVP and the graduation demo must not depend on it.

## 6.2 MVP Number Linking (Claim Code)

- The platform operator registers numbers in Meta, completes display-name and payment setup, and records each number as an available WhatsApp connection with a one-time claim code (stored hashed, with an expiry).
- The owner enters the number and claim code on the Connect WhatsApp screen. The backend validates the code, checks the number is unassigned, assigns it exclusively to the store, marks the claim code used, and sets the connection status to Connected.
- A number can belong to at most one store at a time; a store has at most one connected number in the MVP.
- Numbers used for the project must be dedicated lines, not personal numbers, and must not be active in the WhatsApp phone app.

## 6.3 Production Onboarding (Embedded Signup)

In the production phase, the claim-code screen is replaced by Meta Embedded Signup: the owner signs in with Facebook, selects or creates their WhatsApp Business account and number, and grants the platform permission to send and receive messages on their behalf. The backend exchanges the resulting code for an access token and stores the connection exactly as in Section 6.4, with connection_method = embedded_signup. No other part of the system changes.

## 6.4 WhatsApp Connection Data Model

One table serves both onboarding methods, so the MVP design needs no redesign for production:

**whatsapp_connections**
- id
- store_id (unique; empty while the number is unassigned)
- phone_number
- phone_number_id (unique; Meta's identifier used for webhook routing and sending)
- waba_id (WhatsApp Business account ID)
- meta_business_id (nullable; used by Embedded Signup)
- access_token (encrypted at rest)
- token_expires_at (nullable)
- connection_method: claim_code or embedded_signup
- status: available, connected, or disconnected
- connected_at

**claim_codes** (MVP only; can be dropped after Embedded Signup)
- id
- connection_id
- code_hash
- expires_at
- used_at

Rules:
- The access token and WABA are stored **per connection**, never as one global token for all stores, because Embedded Signup stores each have their own WABA and token, while the MVP demo numbers share the team's.
- Webhook routing is by phone_number_id; sending uses the connection's phone_number_id and token. This is identical for both onboarding methods.
- Conversations, customers, and orders reference store_id only, never connection details.

## 6.5 Messaging Rules: 24-Hour Window and Templates

WhatsApp allows free-form replies only within 24 hours of the customer's last message. Outside that window, only Meta-approved template messages may be sent.

- Each conversation stores last_customer_message_at, updated on every incoming customer message.
- All outgoing messages (agent replies, owner dashboard replies, and order updates) pass through a single send service that checks the window:
  - Inside the window: free-form text.
  - Outside the window: an approved utility template for transactional updates (e.g., order confirmed/shipped), or the message is skipped and the owner is informed.
- The dashboard shows whether the window is open or closed for each conversation, so owners know when they can reply freely.
- Standard Arabic utility templates are provisioned per WhatsApp account during onboarding, and their approval status is tracked.
- The MVP sends no proactive marketing messages. Transactional opt-in is recorded when a customer places an order.

## 6.6 Webhook Handling

- The webhook endpoint uses a public HTTPS URL with a valid TLS certificate.
- Subscription verification follows Meta's challenge protocol; the endpoint subscribes to the messages field.
- Every incoming delivery is authenticated by verifying the X-Hub-Signature-256 HMAC against the app secret before processing.
- The endpoint returns HTTP 200 quickly and processes messages asynchronously, because Meta retries failed deliveries and duplicates are possible.
- Incoming messages are deduplicated by WhatsApp message ID; status callbacks (sent/delivered/read) are recorded but never trigger agent replies.
- The store for an incoming message is resolved from metadata.phone_number_id, and replies are sent from that same number.

## 6.7 Channel Independence

The WhatsApp integration must be independent of the agent's internal logic: the channel layer converts WhatsApp events into internal messages (store, customer, text) and sends agent replies back. This separation allows the agent to be tested independently (including through an internal simulator during development) and makes it easier to support additional communication channels in the future.

# 7. Non-Functional Requirements

## 7.1 Multi-Tenant Isolation

Every store must have access only to its own data.

Tenant isolation must be enforced at the backend and database-access levels. Every tenant-owned record carries store_id, every query is scoped by the trusted store identity, and the LLM has no direct database access.

## 7.2 Security

- Secure authentication for store owners.
- Authorization checks on every dashboard and API operation.
- Protected API credentials; WhatsApp access tokens encrypted at rest and never exposed to the frontend or the LLM.
- Secure webhook verification (Section 6.6).
- Input validation.
- Protection against unauthorized business operations.
- Claim codes stored hashed, single-use, and expiring.

## 7.3 Reliability

- Prevent duplicate order creation (idempotency keys and message deduplication).
- Handle webhook retries safely.
- Maintain consistent inventory through transactional stock updates.
- Handle temporary failures in external integrations (Meta API, model runtime) with retries where safe and graceful fallback messages where not.
- A failure in one store's conversation must not affect other stores.

## 7.4 Performance

- The webhook endpoint acknowledges deliveries within a few seconds; agent processing is asynchronous.
- Agent response-time targets are set from the model benchmark results (Section 5.1) and recorded before deployment; the system must handle concurrent conversations from multiple stores without mixing context.
- Model inference performance and concurrent request handling must be considered during deployment; the model runtime is scaled independently of the backend.

## 7.5 Maintainability

The system should use modular components with clear responsibilities.

The WhatsApp integration, agent orchestration, business logic, and dashboard should remain logically separated. The LLM model and runtime are configuration, not code.

## 7.6 Auditability

Important business operations should be logged, including:
- Order creation, modification, cancellation, and status changes.
- Inventory changes.
- Human handoff start and return to AI.
- WhatsApp number linking and unlinking.
- Significant store data changes.
- Subscription activation, expiry, and agent disabling.

Logging every routine product search is not required.

# 8. Proposed Technology Stack

| Component | Proposed Technology |
|---|---|
| Frontend | React |
| Backend | Python + FastAPI |
| Agent Orchestration | LangGraph |
| LLM | Locally hosted open-weight model; Qwen is a candidate, final choice by benchmark |
| LLM Runtime | Ollama (development), vLLM (deployment) |
| Database | PostgreSQL with pgvector |
| WhatsApp Integration | WhatsApp Business Cloud API |
| Retrieval System | RAG over store policies/FAQs (pgvector) |
| Deployment | Cloud infrastructure |

The stack is preliminary and may be adjusted based on implementation requirements and hardware constraints.

# 9. MVP Scope

The initial release will include:

1. Store registration and onboarding, including claim-code WhatsApp linking of pre-provisioned numbers.
2. Multi-tenant architecture with enforced isolation.
3. Product, variant, and basic inventory management.
4. Shipping-zone configuration and backend-computed totals.
5. WhatsApp Cloud API integration with two real numbers demonstrating two stores.
6. Locally hosted AI agent conversing primarily in Egyptian Arabic.
7. Customer support from store policies and FAQs (RAG).
8. Product search, recommendation, and comparison.
9. Order creation with explicit confirmation, defined lifecycle, and transactional stock handling.
10. Basic order modification and cancellation while NEW.
11. Human handoff through the dashboard.
12. Customer records and order history per store.
13. Store dashboard with basic sales statistics.
14. WhatsApp 24-hour window handling and utility templates for order updates.
15. Input, output, and tool guardrails, including price validation.
16. Basic operational logging and audit trail.

# 10. Future Enhancements

The following features are intentionally excluded from the initial MVP:

- Meta Embedded Signup for self-service connection of owners' own numbers (production phase; requires Tech Provider approval).
- Product image understanding using Vision AI.
- Sending product images through the agent.
- Audio and voice interaction.
- AI agent performance analytics.
- Long-term customer preference learning.
- Advanced inventory management.
- Online payment integration.
- Automated return and exchange processing.
- Multiple stores per owner.
- Employee accounts and role-based access control.
- Platform administrator dashboard.
- Automated subscription billing.
- Additional communication channels.

# 11. Development Strategy

The project will initially be developed and tested locally, then deployed to cloud infrastructure.

Before building on the WhatsApp integration, the team will run a short feasibility spike: create the Meta app, exchange messages with Meta's test number, receive a webhook in the backend, connect one real number until its status is Connected, and exchange messages with it through the API. Only after this spike passes is the WhatsApp path treated as proven.

Implementation milestones:

1. WhatsApp feasibility spike (test number, webhook, one real number).
2. Backend foundation and database design (including whatsapp_connections).
3. Authentication and tenant isolation.
4. Store, product, and shipping-zone management.
5. Inventory and order management with lifecycle and stock rules.
6. WhatsApp integration: claim-code linking, webhook routing by phone_number_id, send service with 24-hour window rules.
7. Local LLM deployment and model benchmarking on the golden test set.
8. LangGraph agent implementation with controlled tools.
9. RAG integration with re-indexing on policy edits.
10. Guardrails and backend tool validation, including price validation.
11. Human handoff and live dashboard chat.
12. React dashboard.
13. Integration testing and deployment.

## 11.1 Required Tests

Testing must cover at least:

- **Tenant isolation:** the same product priced differently in two stores returns each store's own price on its own number; an order placed through store B appears only in store B's dashboard.
- **Inventory correctness:** concurrent orders cannot oversell a variant; cancellation and rejection restore stock; modification adjusts stock by the difference.
- **Order confirmation:** no order exists before explicit customer confirmation; double confirmation and webhook retries create exactly one order.
- **Order lifecycle:** customer modification/cancellation succeeds while NEW and is refused or handed off afterwards.
- **Authorization:** an owner cannot read or modify another store's products, orders, conversations, or customers.
- **Claim-code linking:** a valid code links a number to exactly one store; a used, expired, or wrong code is rejected; an already-linked number cannot be claimed again.
- **Human handoff:** the AI stops replying during handoff, the owner can reply from the dashboard, and returning control resumes AI replies.
- **24-hour window:** free-form replies are sent inside the window; outside it, only approved templates are sent.
- **Language and pricing:** the golden test set passes the agreed intent/tool-call thresholds with zero invented prices.
- **Guardrails:** prompt-injection attempts cannot extract another store's data or force unauthorized tool calls.

# 12. Assumptions, Risks, and Open Decisions

## 12.1 Assumptions

- The team controls at least two dedicated phone lines that are not active in the WhatsApp phone app and can receive SMS for verification.
- A Meta developer account in good standing is available to own the app and business portfolio; team members are added with admin/full-control roles.
- A payment method can be added to the WhatsApp account for messaging beyond free allowances.
- Hardware sufficient for the selected local model (GPU or acceptable CPU inference) is available for development and the demo.

## 12.2 Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Meta account restrictions (new account checks, display-name review delays, payment rejection) | Delays connecting real numbers | Run the feasibility spike early; use an established team account; keep Meta's test number and an internal simulator as fallback so development continues |
| Embedded Signup approval (Tech Provider, business verification, App Review) | Blocks production self-service onboarding | Kept out of the MVP critical path; claim-code linking for the demo; data model already supports Embedded Signup; start approval in parallel |
| Local LLM quality in Egyptian Arabic or unreliable tool calling | Poor conversations, wrong actions | Benchmark candidates on the golden test set before committing; guardrails and backend validation limit damage; model is swappable by configuration |
| Local LLM latency/concurrency on available hardware | Slow replies with multiple stores | vLLM for deployment, async queue, per-conversation ordering, timeouts with fallback/handoff, compact context |
| WhatsApp messaging policy changes (windows, templates, pricing) | Order updates or replies blocked | Central send service enforces current rules in one place; utility templates provisioned early; no marketing messages in MVP |
| Duplicate or out-of-order webhook deliveries | Duplicate orders, wrong stock | Message-ID deduplication, idempotency keys, transactional stock updates |

## 12.3 Open Decisions

- Final LLM model and size, and the response-time targets, after benchmarking (Section 5.1).
- Embedding model for RAG.
- Exact wording and approval of Arabic utility templates.
- Subscription pricing and whether the grace period remains 7 days in production.

---

**End of Version 1.1**
