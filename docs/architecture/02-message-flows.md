# 02 · Message flows

## 1. Customer message to agent reply

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer
    participant M as WhatsApp Cloud API
    participant API as API server (webhook)
    participant DB as PostgreSQL
    participant W as Worker (agent)
    participant L as LLM server

    C->>M: "Do you have the black hoodie in M?"
    M->>API: POST /webhooks/whatsapp
    API->>API: Verify X-Hub-Signature-256
    API->>DB: Find store by phone_number_id
    API->>DB: Save message (duplicate message id is ignored)
    API->>DB: Queue a job for this conversation
    API-->>M: 200 OK
    Note over API,M: Answered in milliseconds, before any AI work
    DB-->>W: Job ready (one run at a time per conversation)
    W->>DB: Load store, customer, recent messages, pending action
    alt Human mode, agent switched off, or subscription past grace
        W->>W: Stop. The message waits in the dashboard inbox
    else Agent mode
        W->>L: Prompt + tool definitions
        L-->>W: Tool call: check_availability
        W->>DB: Read stock and price (this store only)
        W->>L: Tool result
        L-->>W: Draft reply
        W->>W: Output guardrails
        W->>DB: Save reply
        W->>M: Send message
        M->>C: "Yes, the black hoodie in M is in stock for 450"
    end
```

Key points:

- **The store is decided by the backend.** The webhook payload contains the `phone_number_id` of the number that received the message. We look it up in `whatsapp_accounts` to get the store. The LLM is never asked.
- **Duplicates are harmless.** Meta may deliver the same webhook more than once. Each WhatsApp message has a unique id with a unique constraint in `messages`, so the second copy is dropped and no second job is queued.
- **Waiting for the customer to finish typing.** Customers often send several short messages in a row. The agent job waits about 2 seconds, then answers all unanswered messages in one run.
- **Order is kept.** The job queue allows only one run per conversation at a time (a lock keyed by conversation id), so replies never overtake each other.
- **Images, voice notes and stickers** are saved and shown in the dashboard. In the MVP the agent replies that it can only read text and offers a human (SRS §10 defers vision and audio).

## 2. Placing an order with confirmation

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer
    participant A as Agent (LLM)
    participant G as Confirmation gate
    participant S as Orders service
    participant DB as PostgreSQL

    C->>A: "I'll take 2 in size M, same address as last time"
    A->>S: prepare_order(items, address)
    S->>DB: Check variants, stock and prices
    S->>DB: Save pending action (expires in 30 minutes)
    S-->>A: Summary + pending action id
    A->>C: Items, total, address, cash on delivery. Confirm?
    C->>G: "Yes"
    G->>G: Classify reply: confirm, reject or something else
    G->>S: Execute the pending action
    Note over G,S: Called by graph code. The LLM has no create-order tool.
    S->>DB: BEGIN
    S->>DB: Re-check prices and stock, reduce stock
    S->>DB: Insert order (idempotency key = pending action id)
    S->>DB: Audit log entry, COMMIT
    S-->>G: Order 1042 created
    G->>C: "Your order 1042 is confirmed"
```

Rules:

- The summary shown to the customer is built by the backend from database values, not written freely by the LLM.
- If a price or the stock changed between the summary and the "yes", nothing is created. The customer gets a new summary to confirm.
- "No" discards the pending action. Any other reply (for example "make it size L") goes back to the agent, which prepares a new pending action that replaces the old one.
- Executing the same pending action twice returns the same order, so a retried job or a double "yes" never creates two orders (SRS §7.3).
- **Modify** and **cancel** follow the same pattern with `prepare_order_change` and `prepare_cancellation`.

## 3. Order statuses

```mermaid
stateDiagram-v2
    [*] --> placed: customer confirms
    placed --> processing: owner accepts
    processing --> shipped: owner ships
    shipped --> delivered: owner marks delivered
    placed --> cancelled: customer or owner
    processing --> cancelled: customer or owner
    delivered --> [*]
    cancelled --> [*]
```

What the agent may do in each status. This is a **proposed default**, because the SRS doesn't define "eligible" orders.

| Status | Customer can modify through the agent | Customer can cancel through the agent | Stock |
|---|---|---|---|
| `placed` | Yes | Yes | Reduced when the order was placed |
| `processing` | No, handed to the owner | Yes | Reduced |
| `shipped` | No, handed to the owner | No, handed to the owner | Reduced |
| `delivered` | No (returns and exchanges are handed to the owner, SRS §4.6) | No | Reduced |
| `cancelled` | No | No | Returned to stock on cancellation |

For the statistics (SRS §4.9), "new orders" are `placed` and "completed orders" are `delivered`.

## 4. Human handoff

```mermaid
stateDiagram-v2
    direction LR
    [*] --> agent
    agent --> human: handoff triggered
    human --> human: owner replies from dashboard
    human --> agent: owner clicks Return to AI
    note right of human
        The AI stays silent.
        New messages wait in the inbox.
    end note
```

A handoff starts when:

- the customer asks for a human;
- the agent still doesn't understand after 2 clarification attempts (configurable);
- the request needs a person: returns and exchanges, complaints, changes the order status doesn't allow, anything no tool covers;
- the output guardrail rejects the agent's reply twice in a row;
- the owner takes over a conversation from the dashboard.

When it starts, the conversation switches to `human` mode, a `handoffs` row records the reason, the customer is told the store team will reply, any pending action is dropped, and the owner gets a dashboard notification and an email.

When the owner clicks **Return to AI**, the conversation goes back to `agent` mode and the handoff is closed. The agent answers the next customer message and sees the whole history, including the owner's replies.

## 5. WhatsApp's 24-hour window

WhatsApp only allows free-form business messages within 24 hours of the customer's last message. After that, only pre-approved template messages can be sent.

- `conversations.last_customer_message_at` tracks the window.
- The agent only replies to fresh messages, so it is always inside the window.
- The dashboard shows how much time is left. After the window closes, the free-text box is disabled and the owner can send an approved template (for example "We have an update on your request, reply to continue the chat").

## 6. Live updates in the dashboard

1. A service commits a change (new message, new order, handoff…).
2. It runs `NOTIFY store_events` with a small payload: store id, event type and record id. No customer data goes in the payload, and PostgreSQL limits payloads to 8000 bytes.
3. The API server `LISTEN`s, finds the WebSocket connections of that store's owner and forwards the event.
4. The dashboard refetches the affected data through the normal REST API, so permissions are checked again.

## 7. Failure handling

| What goes wrong | What happens |
|---|---|
| Meta sends the same webhook twice | The unique message id drops the copy. No second agent run. |
| The worker crashes during a run | The job is retried. Order execution is idempotent through the pending action id. |
| The LLM server is slow or down | Timeout, then the job retries with backoff. After the last attempt the customer gets "the store team will reply shortly" and the conversation is handed to the owner. |
| Sending to WhatsApp fails | The send job retries with backoff. The delivery status is stored on the message, and permanent failures show in the dashboard. |
| Stock runs out between the summary and the "yes" | The conditional stock update fails, the transaction rolls back, and the agent offers alternatives. |
| The customer confirms twice | The same pending action returns the same order. |
| The email provider is down | The email job retries. The dashboard notification is already saved. |
