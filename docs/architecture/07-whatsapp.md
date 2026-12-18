# 07 · WhatsApp integration

How we use the WhatsApp Business Cloud API (Meta), following SRS v1.1 §6. Code for this arrives in milestone 6. This document fixes the design that the earlier milestones already build on, such as the database tables and the "agent needs a connected number" rule.

## Two onboarding phases, one data model

| | MVP: claim code | Production: Embedded Signup |
|---|---|---|
| Who owns the number | The platform team, in the team's own Meta app and WhatsApp Business account (WABA) | The store owner, in their own WABA |
| Who sets it up in Meta | A platform operator (team member): SMS verification, display name, payment method | The owner, inside Meta's signup popup |
| How it reaches a store | The operator records the number with a one-time **claim code**. The owner types the number and code on the *Connect WhatsApp* screen. | The owner clicks *Connect with Facebook* and picks or creates their business account and number |
| Access token | A copy of the team's system-user token on each connection row | Each store's own token from the signup |
| Meta approval needed | None: our own numbers in our own app | Tech Provider status, business verification and App Review |
| `connection_method` | `claim_code` | `embedded_signup` |

Embedded Signup depends on Meta approvals the team doesn't control, so the MVP and the graduation demo must not need it (SRS §6.1). Both phases write the same `whatsapp_connections` row. Everything after the number is assigned works the same way: webhook routing, sending, conversations and orders.

For the demo (SRS §4.1), two pre-provisioned numbers are used. One is already linked to a store, which shows that two stores are kept apart. The other is unassigned and has a fresh claim code, so signup and linking can be shown live.

## Data model

```mermaid
erDiagram
    STORES ||--o| WHATSAPP_CONNECTIONS : "connected through"
    WHATSAPP_CONNECTIONS ||--o{ CLAIM_CODES : "claimed with"

    WHATSAPP_CONNECTIONS {
        uuid id PK
        uuid store_id FK "unique, empty while available"
        text phone_number UK "digits, international format"
        text phone_number_id UK "Meta's id: routes webhooks, used to send"
        text waba_id "WhatsApp Business account"
        text meta_business_id "Embedded Signup only"
        text access_token_encrypted "per connection, encrypted"
        timestamptz token_expires_at "empty if it never expires"
        text connection_method "claim_code or embedded_signup"
        text status "available, connected, disconnected"
        timestamptz connected_at
    }
    CLAIM_CODES {
        uuid id PK
        uuid connection_id FK
        text code_hash "the code itself is never stored"
        timestamptz expires_at
        timestamptz used_at "single use"
        int failed_attempts "locks after too many wrong guesses"
    }
    WHATSAPP_TEMPLATES {
        uuid id PK
        text waba_id "templates belong to a business account"
        text purpose "order_confirmed, order_shipped..."
        text name
        text language "ar"
        text status "pending, approved, rejected, paused, disabled"
        text body "approved text with placeholders"
    }
```

Rules (SRS §6.4):

- **A number belongs to at most one store, and a store has at most one number.** `store_id` and `phone_number_id` are both unique.
- **`available` means unassigned.** A check constraint keeps `status = 'available'` and an empty `store_id` together. A `disconnected` number still belongs to its store. Only an operator releases it back to `available`.
- **Tokens are stored per connection, never as one global token.** They are encrypted with `TOKEN_ENCRYPTION_KEY` and never sent to the dashboard or the LLM. In the MVP all numbers hold a copy of the team's token. With Embedded Signup each store has its own.
- **Conversations, customers and orders reference `store_id` only**, never connection details. Changing a store's number doesn't touch its history.
- **No row-level security** on these three tables: a webhook must find the store *before* any store is selected. Only the `channels` module reads them.
- **Templates are keyed by `waba_id`**, because Meta approves templates per business account. In the MVP every number shares the team's account, so one approved set covers them all.

### Connection status

```mermaid
stateDiagram-v2
    [*] --> available: operator adds a number (claim code)
    available --> connected: owner enters a valid claim code
    [*] --> connected: Embedded Signup (production)
    connected --> disconnected: token revoked or expired, number removed in Meta
    disconnected --> connected: fixed (new token)
    disconnected --> available: operator releases the number and issues a new code
```

The agent can be switched on only while the store's number is `connected` (SRS §4.1). It answers only when the switch is on and the subscription is active or in its grace period (SRS §4.12).

## MVP: provisioning and claiming a number

### What the operator does

1. **In Meta:** add the number to the team's WhatsApp Business account. Verify it by SMS, set the display name and wait for its review, and make sure a payment method is set. The line must be dedicated: not a personal number and not active in the WhatsApp phone app (SRS §6.2).
2. **Record it in our database** with the operator command:

   ```bash
   uv run python -m app.ops whatsapp add-number --phone-number 201001234567 \
       --phone-number-id <id from Meta> --waba-id <id from Meta>
   ```

   The command reads the access token from the `WHATSAPP_OPERATOR_TOKEN` environment variable, never from the command line, so it doesn't end up in shell history. It checks the token with Meta, encrypts it and saves the number as `available`.
3. **Issue a claim code:**

   ```bash
   uv run python -m app.ops whatsapp issue-code --phone-number 201001234567
   ```

   It prints a random code once, for example `K7QF-2M9X-PT4H`, and stores only its hash. The code expires after `CLAIM_CODE_TTL_HOURS` (default 72). Issuing a new code cancels the old one.
4. Give the owner the number and the code through a private channel.

### What the owner does

```mermaid
sequenceDiagram
    autonumber
    actor O as Owner
    participant D as Dashboard
    participant API as API server
    participant DB as PostgreSQL

    O->>D: Connect WhatsApp: number + claim code
    D->>API: POST /api/v1/whatsapp/claim
    API->>DB: BEGIN, lock the connection row for this number
    alt No such number, not available, no open code, expired or locked
        API-->>D: 400 "This number and code don't match"
    else Wrong code
        API->>DB: failed_attempts + 1, COMMIT
        API-->>D: 400 "This number and code don't match"
    else Code matches
        API->>DB: store_id = owner's store, status = connected, connected_at = now
        API->>DB: claim code used_at = now
        API->>DB: Audit log "whatsapp.connected", COMMIT
        API-->>D: Connected
        D->>O: "WhatsApp connected. You can switch the AI agent on."
    end
```

- Every failure answers with the same message, so the screen can't be used to find out which numbers exist.
- After 5 wrong guesses (`CLAIM_CODE_MAX_ATTEMPTS`) the code is locked and the operator must issue a new one.
- A store that already has a number gets `409`. A number that is already linked can't be claimed again (SRS §11.1).
- The row lock means two owners entering the same code at the same moment can't both win.
- The MVP's claim check needs no call to Meta: the operator already set everything up.

## Production: Embedded Signup

The *Connect WhatsApp* screen shows Meta's *Connect with Facebook* button instead of the claim-code form. The owner signs in, picks or creates their business account and number, and grants our app permission to send and receive messages for it. The dashboard receives a one-time code plus the business account and phone number ids. The API server then:

1. exchanges the code for an access token through the Graph API;
2. subscribes our app to the owner's business account, so its webhooks reach us;
3. registers the number for the Cloud API if needed;
4. saves the `whatsapp_connections` row with `connection_method = embedded_signup`, `status = connected`, the owner's own token and its expiry;
5. creates the standard utility templates in the owner's business account (see below).

Nothing outside the `channels` module changes. `claim_codes` can then be dropped.

## Receiving messages: the webhook

One webhook URL serves every number: `https://<our domain>/webhooks/whatsapp`.

| Step | What happens |
|---|---|
| Verification (`GET`) | Meta sends `hub.mode=subscribe`, `hub.verify_token` and `hub.challenge`. If the token equals `WHATSAPP_VERIFY_TOKEN`, we answer with the challenge. We subscribe to the `messages` field. |
| Signature (`POST`) | Before parsing anything, we compute HMAC-SHA256 of the raw body with `WHATSAPP_APP_SECRET` and compare it in constant time with the `X-Hub-Signature-256` header (`sha256=<hex>`). A mismatch is rejected and logged. |
| Routing | `entry[].changes[].value.metadata.phone_number_id` → the `connected` row in `whatsapp_connections` → `store_id`. An unknown or disconnected number is logged and ignored. |
| Messages | Each message is saved with its WhatsApp message id. `messages.channel_message_id` is unique per store, so a re-delivered webhook is dropped. The customer is created on first contact (same phone in two stores = two customers). `conversations.last_customer_message_at` is updated, and an agent job is queued unless the conversation is AI-paused, the agent is switched off, or the subscription is past its grace period. |
| Status callbacks | `sent`, `delivered`, `read` and `failed` update `delivery_status` on our outgoing message with that id. They never trigger an agent reply. A late `delivered` never overwrites `read`. |
| Answer | `200 OK` as soon as the data is saved. The agent runs in the worker (SRS §6.6), because Meta resends deliveries that are slow or fail. |

Replies always go out from the number that received the message, which is the store's only connection.

## Sending messages: one send service

Every outgoing message goes through the same service: agent replies, owner replies from the dashboard, and order updates (SRS §6.5).

```mermaid
flowchart TD
    out["Outgoing message<br/>agent reply · owner reply · order update"] --> conn{"Store has a<br/>connected number?"}
    conn -->|no| skip["Not sent: saved as skipped,<br/>owner notified"]
    conn -->|yes| win{"Within 24 hours of the<br/>customer's last message?"}
    win -->|yes| text["Send free-form text"]
    win -->|no| upd{"Order update with an<br/>approved template?"}
    upd -->|yes| tpl["Send the utility template<br/>with the order's values"]
    upd -->|no| skip
    text --> api["POST /{phone_number_id}/messages<br/>with the connection's own token"]
    tpl --> api
    api -->|"network error, 5xx, rate limit"| retry["Retry with backoff"]
    api -->|"accepted"| saved["Save WhatsApp message id,<br/>status = sent"]
    api -->|"permanent error"| failed["status = failed,<br/>shown in the dashboard"]
```

- The dashboard shows for each conversation whether the window is open and how long is left. While it is closed, the free-text box is disabled.
- The agent always answers fresh customer messages, so its replies are inside the window. They still pass through the same service.
- The MVP sends no marketing messages. A customer's transactional opt-in is recorded (`customers.transactional_opt_in_at`) when they place their first order.

## Utility templates

Standard Arabic utility templates are created in each business account during onboarding (in the MVP, once in the team's account). Their approval status is tracked in `whatsapp_templates` and refreshed from Meta by a daily worker job and by an operator command. Only `approved` templates are used.

Proposed set. The exact wording still needs team agreement and Meta approval (SRS §12.3):

| Purpose | Draft text (Standard Arabic) | Placeholders |
|---|---|---|
| `order_confirmed` | تم تأكيد طلبك رقم {{1}} من متجر {{2}}، وسنبلغك عند شحنه. | order number, store name |
| `order_shipped` | تم شحن طلبك رقم {{1}} من متجر {{2}}. المبلغ المطلوب عند الاستلام: {{3}}. | order number, store name, total |
| `order_delivered` | تم تسليم طلبك رقم {{1}} من متجر {{2}}. شكرًا لتسوقك معنا. | order number, store name |
| `order_cancelled` | تم إلغاء طلبك رقم {{1}} من متجر {{2}}. للاستفسار يمكنك الرد على هذه الرسالة. | order number, store name |
| `order_rejected` | نعتذر، لم يتمكن متجر {{2}} من تنفيذ طلبك رقم {{1}}. للاستفسار يمكنك الرد على هذه الرسالة. | order number, store name |

## Configuration

| Variable | Purpose |
|---|---|
| `WHATSAPP_APP_ID`, `WHATSAPP_APP_SECRET` | The team's Meta app. The secret checks webhook signatures. |
| `WHATSAPP_VERIFY_TOKEN` | Our answer to Meta's webhook verification request |
| `WHATSAPP_GRAPH_API_VERSION` | Graph API version used for every call, for example `v23.0` |
| `TOKEN_ENCRYPTION_KEY` | Encrypts each connection's access token in the database |
| `CLAIM_CODE_TTL_HOURS`, `CLAIM_CODE_MAX_ATTEMPTS` | Claim code lifetime (default 72 hours) and wrong guesses allowed (default 5) |
| `WHATSAPP_OPERATOR_TOKEN` | Only for the operator's `add-number` command, never for the running servers |

## Feasibility spike (SRS milestone 1)

Before milestone 6 builds on WhatsApp, the team proves the Meta side works (SRS §11). This is done in Meta's dashboard, with no code from this repository.

1. **Meta app.** Create a Business-type app with the WhatsApp product under an established developer account. Add every team member as an admin (SRS §12.1).
2. **Test number, sending.** Add your phone as a test recipient and send the `hello_world` template through the API:

   ```bash
   curl -X POST "https://graph.facebook.com/$GRAPH_VERSION/$TEST_PHONE_NUMBER_ID/messages" \
     -H "Authorization: Bearer $TEMPORARY_TOKEN" -H "Content-Type: application/json" \
     -d '{"messaging_product":"whatsapp","to":"2010XXXXXXXX","type":"template",
          "template":{"name":"hello_world","language":{"code":"en_US"}}}'
   ```

3. **Webhook.** Expose a local endpoint over HTTPS with a tunnel (cloudflared or ngrok), set it as the webhook with a verify token, and subscribe to `messages`. Reply from your phone and check that the message arrives with a valid `X-Hub-Signature-256`.
4. **Free-form text.** Within 24 hours of your reply, send a plain `"type": "text"` message and receive it.
5. **One real number.** Add a dedicated line to the team's business account: SMS verification, display name, payment method. Wait until WhatsApp Manager shows it as connected.
6. **Real number, both ways.** Exchange messages with it through the API, as in steps 2 to 4.
7. **Permanent token.** Create a system user with a non-expiring token (the temporary token lasts about a day).
8. **Record the ids** (app id, business account id, phone number ids) in the team's password manager. Never put tokens or secrets in git.

The spike passes when steps 1 to 7 work. Until then, and in tests, the platform runs on the internal simulator channel and a fake Graph API client, so development doesn't wait for Meta (SRS §12.2).
