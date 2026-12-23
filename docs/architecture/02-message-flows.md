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

    C->>M: "عندكم الهودي الأسود مقاس M؟"
    M->>API: POST /webhooks/whatsapp
    API->>API: Verify X-Hub-Signature-256
    API->>DB: Find store by phone_number_id (whatsapp_connections)
    API->>DB: Save message (duplicate message id is ignored)
    API->>DB: Queue a job for this conversation
    API-->>M: 200 OK
    Note over API,M: Answered in milliseconds, before any AI work
    DB-->>W: Job ready (one run at a time per conversation)
    W->>DB: Load store, customer, recent messages, pending action
    alt AI paused, agent switched off, or subscription past grace
        W->>W: Stop. The message waits in the dashboard inbox
    else Agent answers
        W->>L: Prompt + tool definitions
        L-->>W: Tool call: check_availability
        W->>DB: Read stock and price (this store only)
        W->>L: Tool result
        L-->>W: Draft reply
        W->>W: Output guardrails (every price must come from a tool)
        W->>DB: Save reply
        W->>M: Send through the send service (24-hour window rules)
        M->>C: "أيوه، الهودي الأسود مقاس M متوفر وسعره 450 جنيه"
    end
```

Key points:

- **The store is decided by the backend.** The webhook payload contains the `phone_number_id` of the number that received the message. We look it up in `whatsapp_connections` to get the store. The LLM is never asked. Details in [07 WhatsApp](07-whatsapp.md#receiving-messages-the-webhook).
- **Duplicates are harmless.** Meta may deliver the same webhook more than once. Each WhatsApp message has a unique id with a unique constraint in `messages`, so the second copy is dropped and no second job is queued.
- **Status callbacks** (sent, delivered, read, failed) only update the stored message. They never start an agent run.
- **Waiting for the customer to finish typing.** Customers often send several short messages in a row. The agent job waits about 2 seconds, then answers all unanswered messages in one run.
- **Order is kept.** The job queue allows only one run per conversation at a time (a lock keyed by conversation id), so replies never overtake each other. Different conversations run in parallel up to a global limit (SRS §5.1).
- **Every run is bounded.** A run has a timeout and a maximum number of tool calls. If it hits either, or fails repeatedly, the customer gets a polite fallback message and the conversation is handed to the owner.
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

    C->>A: "هاخد 2 مقاس M، نفس العنوان اللي في المعادي"
    A->>S: prepare_order(items, name, phone, address, governorate)
    S->>DB: Check variants, stock and prices
    S->>DB: Shipping fee from the store's zone for this governorate
    S->>DB: Save pending action (expires in 30 minutes)
    S-->>A: Summary + pending action id
    A->>C: Items, unit prices, shipping, total, cash on delivery. Confirm?
    C->>G: "تمام، أكد"
    G->>G: Classify reply: confirm, reject or something else
    G->>S: Execute the pending action
    Note over G,S: Called by graph code. The LLM has no create-order tool.
    S->>DB: BEGIN
    S->>DB: Re-check prices, reduce stock only if enough remains
    S->>DB: Insert order as NEW (idempotency key = pending action id)
    S->>DB: Record transactional opt-in, audit log entry, COMMIT
    S-->>G: Order 1042 created
    G->>C: "طلبك رقم 1042 اتسجل، وهيتأكد من المحل قريب"
```

Rules:

- **No stock is held while the customer decides** (SRS §4.6.3). Stock is reduced only when the confirmed order is created, with `UPDATE … SET stock_quantity = stock_quantity - :qty WHERE … AND stock_quantity >= :qty`. If any line fails, nothing is created and the customer is told.
- The summary shown to the customer is built by the backend from database values, not written freely by the LLM. The LLM never adds up prices.
- **Shipping:** the fee comes from the store's zone for the delivery governorate, then the store's default fee. It is zero when the subtotal reaches the free-shipping threshold. If the store doesn't deliver there and has no default fee, no order can be prepared and the agent offers a human (SRS §4.6.5).
- If a price or the stock changed between the summary and the "yes", nothing is created. The customer gets a new summary to confirm.
- "No" discards the pending action. Any other reply (for example "make it size L") goes back to the agent, which prepares a new pending action that replaces the old one.
- Executing the same pending action twice returns the same order, so a retried job or a double "yes" never creates two orders (SRS §4.6.4, §7.3).
- **Modify** and **cancel** follow the same pattern with `prepare_order_change` and `prepare_cancellation`, and only while the order is `NEW`. A change adjusts stock by the difference in the same transaction.

## 3. Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> NEW: customer confirms
    NEW --> CONFIRMED: owner accepts
    CONFIRMED --> SHIPPED: owner ships
    SHIPPED --> DELIVERED: owner marks delivered (cash collected)
    NEW --> CANCELLED: customer or owner
    CONFIRMED --> CANCELLED: owner only
    NEW --> REJECTED: owner refuses
    DELIVERED --> [*]
    CANCELLED --> [*]
    REJECTED --> [*]
```

Exactly as SRS §4.6.1. Every other transition is refused by the orders service.

| Status | Customer, through the agent | Owner, from the dashboard | Stock |
|---|---|---|---|
| `NEW` | Can modify or cancel (with confirmation) | Confirm, reject or cancel | Reduced when the order was created |
| `CONFIRMED` | Change requests are handed to the owner | Ship or cancel | Reduced |
| `SHIPPED` | No changes possible | Mark delivered | Reduced |
| `DELIVERED` | Returns and exchanges are handed to the owner (SRS §4.7) | – | Reduced |
| `CANCELLED` | – | – | Restored on cancellation |
| `REJECTED` | – | – | Restored on rejection |

The database backs this up. Each status has its timestamp column (`confirmed_at`, `shipped_at` and so on), and check constraints keep them consistent. A customer cancellation can't exist on an order that was ever confirmed.

When the owner confirms, ships, delivers, cancels or rejects, the customer is told through the send service. Outside the 24-hour window, the approved utility template for that status is used.

**Sales statistics** (SRS §4.10): total sales is the sum of `DELIVERED` totals (cash actually collected). Orders are counted by status. Best sellers are ranked by delivered quantity.

## 4. Human handoff

```mermaid
stateDiagram-v2
    direction LR
    [*] --> ai_answers
    ai_answers --> ai_paused: handoff starts
    ai_paused --> ai_paused: owner replies from dashboard
    ai_paused --> ai_answers: owner clicks Return to AI
    note right of ai_paused
        conversations.ai_paused = true.
        The AI stays silent.
        New messages wait in the inbox.
    end note
```

A handoff starts when (SRS §4.8):

- the customer asks for a human;
- the agent still doesn't understand after 2 clarification attempts (configurable);
- the request needs a person: returns and exchanges, changes or cancellations of orders that are no longer `NEW`, complaints, anything no tool covers;
- the store doesn't deliver to the customer's governorate;
- the output guardrail rejects the agent's reply twice in a row, or the agent run times out or keeps failing;
- the owner takes over a conversation from the dashboard.

When it starts, the conversation's `ai_paused` flag is set, a `handoffs` row records the reason, the customer is told the store team will reply, any pending action is dropped, and the owner gets a dashboard notification and an email.

The owner's replies go through the same send service as the agent's, so the 24-hour window rules apply to them too. The dashboard shows new handoffs and incoming messages in near real time.

When the owner clicks **Return to AI**, `ai_paused` is cleared and the handoff is closed. The agent answers the next customer message and sees the conversation history, including the owner's replies.

## 5. WhatsApp's 24-hour window

WhatsApp allows free-form business messages only within 24 hours of the customer's last message. After that, only Meta-approved template messages can be sent.

- `conversations.last_customer_message_at` is updated on every incoming customer message.
- The send service checks the window for every outgoing message. Inside the window it sends free-form text. Outside the window, an order update uses its approved utility template. Anything else is skipped, saved with status `skipped`, and the owner is told.
- The dashboard shows whether the window is open and how much time is left. While it is closed, the free-text box is disabled.

Details and the draft templates are in [07 WhatsApp](07-whatsapp.md#sending-messages-one-send-service).

## 6. Live updates in the dashboard

1. A service commits a change (new message, new order, handoff…).
2. It runs `NOTIFY store_events` with a small payload: store id, event type and record id. No customer data goes in the payload, and PostgreSQL limits payloads to 8000 bytes.
3. The API server `LISTEN`s, finds the WebSocket connections of that store's owner and forwards the event.
4. The dashboard refetches the affected data through the normal REST API, so permissions are checked again.

## 7. Failure handling

| What goes wrong | What happens |
|---|---|
| Meta sends the same webhook twice | The unique message id drops the copy. No second agent run. |
| A webhook has a bad signature | Rejected before parsing, and logged. |
| The worker crashes during a run | The job is retried. Order execution is idempotent through the pending action id. |
| The LLM server is slow or down | Each run has a timeout and a cap on tool calls. After the last retry the customer gets a polite fallback message ("the store team will reply shortly") and the conversation is handed to the owner. |
| Sending to WhatsApp fails | Network errors, server errors and rate limits are retried with backoff. Permanent failures are stored on the message and shown in the dashboard. |
| The 24-hour window has closed | Order updates use their template; other messages are skipped and the owner is told. |
| Stock runs out between the summary and the "yes" | The conditional stock update fails, the transaction rolls back, nothing is created, and the agent offers alternatives. |
| The customer confirms twice | The same pending action returns the same order. |
| One store's conversation keeps failing | Its jobs fail and retry on their own. Other stores' conversations keep running (SRS §7.3). |
| The email provider is down | The email job retries. The dashboard notification is already saved. |
