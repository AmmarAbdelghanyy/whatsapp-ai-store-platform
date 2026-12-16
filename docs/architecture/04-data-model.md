# 04 · Data model and tenant isolation

## How store data is kept apart

```mermaid
flowchart LR
    subgraph dash["Dashboard request"]
        jwt["Login token"] --> user["users row"] --> s1["store id"]
    end
    subgraph hook["WhatsApp webhook"]
        pid["phone_number_id<br/>in the payload"] --> acct["whatsapp_accounts row"] --> s2["store id"]
    end
    s1 --> ctx["TenantContext"]
    s2 --> ctx
    ctx --> tx["Every transaction starts with<br/>SET LOCAL app.current_store_id"]
    tx --> rls["Row-level security policy<br/>on every store table"]
```

1. **Every store table has a `store_id` column.** Products, variants, customers, orders, messages, knowledge chunks: all of them.
2. **Row-level security (RLS) is on for every store table.** Its policy allows only rows where `store_id` equals the transaction's `app.current_store_id`. If that setting is missing, the policy matches **no rows**, so a forgotten setting fails closed instead of leaking data.
3. **The application connects with a restricted database role** that is not the table owner and can't bypass RLS. Migrations run with a separate owner role.
4. **Composite foreign keys** such as `(store_id, variant_id)` → `product_variants (store_id, id)` make it impossible for an order in one store to point at another store's product.
5. **The store id comes only from trusted code:** the login token or the receiving WhatsApp number. Never from a request body or the LLM.

**Tables without RLS:** `users`, `auth_sessions`, `stores`, `subscriptions` and `whatsapp_accounts`. These are read *before* the store is known (login, webhook routing). Only the `identity`, `stores` and `channels` modules may query them.

The schema has **20 tables**: these 5, plus the 15 store tables under RLS. They are created by `backend/migrations/versions/0001_initial_schema.py`; later migrations in the same folder change them.

## Stores, catalog and orders

```mermaid
erDiagram
    USERS ||--o| STORES : owns
    USERS ||--o{ AUTH_SESSIONS : "logs in with"
    STORES ||--o{ SUBSCRIPTIONS : has
    STORES ||--o| WHATSAPP_ACCOUNTS : connects
    STORES ||--o{ PRODUCTS : sells
    PRODUCTS ||--|{ PRODUCT_VARIANTS : "comes in"
    PRODUCT_VARIANTS ||--o{ INVENTORY_MOVEMENTS : "stock history"
    STORES ||--o{ CUSTOMERS : serves
    CUSTOMERS ||--o{ CUSTOMER_ADDRESSES : saves
    CUSTOMERS ||--o{ ORDERS : places
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCT_VARIANTS ||--o{ ORDER_ITEMS : "ordered as"
    ORDERS ||--o{ INVENTORY_MOVEMENTS : causes

    USERS {
        uuid id PK
        text email UK
        text password_hash
        text full_name
    }
    AUTH_SESSIONS {
        uuid id PK
        uuid user_id FK
        text refresh_token_hash UK "only the hash is stored"
        timestamptz expires_at
        timestamptz revoked_at
    }
    STORES {
        uuid id PK
        uuid owner_id FK "one store per owner in the MVP"
        text name
        text business_type "clothing first"
        char currency
        text timezone
        jsonb working_hours
        bool agent_enabled
        numeric shipping_fee "flat fee for now"
        int low_stock_threshold
        int last_order_number "per-store order numbers"
    }
    SUBSCRIPTIONS {
        uuid id PK
        uuid store_id FK
        text plan "monthly or yearly"
        timestamptz starts_at
        timestamptz ends_at
    }
    WHATSAPP_ACCOUNTS {
        uuid id PK
        uuid store_id FK
        text phone_number_id UK "routes webhooks to the store"
        text waba_id
        text display_phone_number
        text access_token_encrypted
        text status
    }
    PRODUCTS {
        uuid id PK
        uuid store_id FK
        text name
        text description
        text category
        jsonb attributes "material, fit..."
        numeric base_price
        bool is_active
    }
    PRODUCT_VARIANTS {
        uuid id PK
        uuid store_id FK
        uuid product_id FK
        text sku
        jsonb options "size, colour"
        numeric price "empty means base price"
        int stock_quantity "never below zero"
        int position "display order"
    }
    INVENTORY_MOVEMENTS {
        uuid id PK
        uuid store_id FK
        uuid variant_id FK
        uuid order_id FK
        int delta
        text reason "restock, order, cancel, adjustment"
    }
    CUSTOMERS {
        uuid id PK
        uuid store_id FK
        text wa_phone "unique per store"
        text name
    }
    CUSTOMER_ADDRESSES {
        uuid id PK
        uuid store_id FK
        uuid customer_id FK
        text city
        text area
        text address_line
        bool is_default
    }
    ORDERS {
        uuid id PK
        uuid store_id FK
        uuid customer_id FK
        int order_number "unique per store"
        text status
        numeric subtotal
        numeric shipping_fee
        numeric total
        jsonb delivery_address "copy at order time"
        text payment_method "cod"
        text idempotency_key "unique per store"
    }
    ORDER_ITEMS {
        uuid id PK
        uuid store_id FK
        uuid order_id FK
        uuid variant_id FK
        text product_name "copy at order time"
        jsonb variant_options "copy at order time"
        numeric unit_price "copy at order time"
        int quantity
    }
```

## Conversations, knowledge and operations

```mermaid
erDiagram
    STORES ||--o{ CUSTOMERS : serves
    CUSTOMERS ||--o{ CONVERSATIONS : "chats in"
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ HANDOFFS : has
    CONVERSATIONS ||--o{ PENDING_ACTIONS : awaits
    STORES ||--o{ KNOWLEDGE_DOCUMENTS : publishes
    KNOWLEDGE_DOCUMENTS ||--|{ KNOWLEDGE_CHUNKS : "split into"
    STORES ||--o{ NOTIFICATIONS : receives
    STORES ||--o{ AUDIT_LOGS : records

    CONVERSATIONS {
        uuid id PK
        uuid store_id FK
        uuid customer_id FK
        text channel "whatsapp or playground"
        text mode "agent or human"
        timestamptz last_customer_message_at "24-hour window"
    }
    MESSAGES {
        uuid id PK
        uuid store_id FK
        uuid conversation_id FK
        text direction "inbound or outbound"
        text sender_type "customer, agent, owner, system"
        text message_type "text, image, audio..."
        text body
        text channel_message_id "unique per store, stops duplicates"
        text delivery_status
    }
    HANDOFFS {
        uuid id PK
        uuid store_id FK
        uuid conversation_id FK
        text reason
        text status "open or resolved"
        timestamptz resolved_at
    }
    PENDING_ACTIONS {
        uuid id PK
        uuid store_id FK
        uuid conversation_id FK
        text action_type "create, modify, cancel"
        jsonb payload
        text summary "what the customer saw"
        text status
        timestamptz expires_at
    }
    KNOWLEDGE_DOCUMENTS {
        uuid id PK
        uuid store_id FK
        text kind "shipping, returns, faq, other"
        text title
        text content
    }
    KNOWLEDGE_CHUNKS {
        uuid id PK
        uuid store_id FK
        uuid document_id FK
        text content
        vector embedding
    }
    NOTIFICATIONS {
        uuid id PK
        uuid store_id FK
        text type
        jsonb data
        timestamptz read_at
        timestamptz emailed_at
    }
    AUDIT_LOGS {
        uuid id PK
        uuid store_id FK
        text actor_type "owner, agent, system"
        text action "order.created..."
        text entity_type
        uuid entity_id
        jsonb data
    }
```

**Tables managed by libraries:** the Procrastinate job queue tables and LangGraph's checkpoint tables. Checkpoints are keyed by conversation id, which is a random UUID that only backend code knows.

## Consistency rules

| Rule | How |
|---|---|
| Stock never goes below zero | `UPDATE product_variants SET stock_quantity = stock_quantity - :qty WHERE id = :id AND stock_quantity >= :qty`. If no row is updated, the item is out of stock and the whole transaction rolls back. A `CHECK (stock_quantity >= 0)` constraint backs this up. |
| Every stock change is explained | Each change adds an `inventory_movements` row in the same transaction, with a reason and the order if there is one. |
| Order and stock change together | Inserting the order, its items, the stock updates and the audit entry happen in one transaction. |
| Old orders don't change when products do | Order items copy the product name, options and unit price. Orders copy the delivery address. |
| No duplicate orders | `orders.idempotency_key` (the pending action id) is unique per store. |
| No duplicate messages | `messages.channel_message_id` (the WhatsApp message id) is unique per store. |
| One store per owner | `stores.owner_id` is unique (SRS §3.1). Removing this constraint later allows several stores per owner. |
| Money is exact | `NUMERIC(12,2)` columns, never floating point. The currency is set per store. |
| Ids can't be guessed | UUID primary keys. Customers and owners see the per-store `order_number` instead. |
| Deleting a product keeps history | Products and variants that appear in orders are deactivated, not deleted. |
