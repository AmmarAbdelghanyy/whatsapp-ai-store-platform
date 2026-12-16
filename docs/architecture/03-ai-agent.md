# 03 · AI agent

## Design principles

1. **The LLM talks, the backend decides.** Prices, stock, totals and order statuses always come from services. Changes to orders need the customer's explicit confirmation and are executed by backend code.
2. **A small set of tools**, each limited to the current store and the current customer.
3. **One graph for every store.** Store differences come from data (profile, policies, products), not from per-store code.
4. **Four layers of guardrails:** input, tool, output and backend (SRS §5.4).

## Graph

The agent is a LangGraph `StateGraph`. Each run handles the customer's new messages for one conversation. Its state is saved by LangGraph's PostgreSQL checkpointer, with the conversation id as the thread id.

```mermaid
flowchart TD
    start(["New customer messages"]) --> load["load_context<br/>store, customer, recent messages,<br/>pending action"]
    load --> inguard{"input_guardrail"}
    inguard -->|"injection or abuse"| safe["safe_reply"]
    inguard -->|"pending action waiting"| gate{"confirmation_gate"}
    inguard -->|ok| agent["agent<br/>LLM with tools"]
    gate -->|confirm| exec["execute_action<br/>orders service"]
    gate -->|reject| discard["discard_action"]
    discard --> agent
    gate -->|"something else"| agent
    agent -->|"tool calls"| tools["tool_executor<br/>validate arguments,<br/>limit to store and customer"]
    tools --> agent
    agent -->|"needs a human"| handoff["handoff<br/>human mode, notify owner"]
    agent -->|"final answer"| outguard{"output_guardrail"}
    outguard -->|"fails the first time"| agent
    outguard -->|"fails again"| handoff
    outguard -->|ok| send["send_reply"]
    exec --> send
    safe --> send
    handoff --> send
    send --> stop(["End: state saved"])
```

| Node | Job |
|---|---|
| `load_context` | Loads the store profile, the customer, the last messages plus a running summary of older ones, and any pending action. All of it comes from trusted backend code. |
| `input_guardrail` | Checks the new messages (see guardrails below) and routes to the confirmation gate when a pending action is waiting. |
| `confirmation_gate` | Classifies the reply to a summary as confirm, reject or something else. Only an explicit confirmation leads to execution. |
| `execute_action` | Calls the orders service to carry out the pending action, which re-checks everything in one transaction. |
| `agent` | The LLM call, with the system prompt, store facts, conversation and tool definitions. |
| `tool_executor` | Runs the tools the LLM asked for, after validation. Errors go back to the LLM as tool results so it can correct itself. |
| `output_guardrail` | Checks the draft reply before it is sent. |
| `handoff` | Switches the conversation to human mode, records the reason, notifies the owner and tells the customer. |
| `send_reply` | Saves the reply and hands it to the channel adapter. |

The agent state also counts clarification attempts. After 2 failed attempts the agent hands off (SRS §4.7).

## Tools

The tool functions receive the store and customer from the run's context, never from the LLM. No tool takes a `store_id` or `customer_id` argument.

| Tool | Type | What it does |
|---|---|---|
| `search_products(query, filters)` | read | Searches this store's active products by text, category, size, colour and price range |
| `get_product_details(product_id)` | read | Description, variants, current prices and stock |
| `check_availability(product_id, options, quantity)` | read | Whether a variant is in stock and its current price |
| `get_store_info(topic)` | read | Working hours, contact details and address from the store profile |
| `search_knowledge(question)` | read (RAG) | The most relevant passages from this store's policies, FAQs and documents |
| `get_customer_profile()` | read | The current customer's name and saved addresses |
| `list_my_orders()` | read | The current customer's recent orders and their statuses |
| `prepare_order(items, address, name)` | propose | Validates the order, computes the total and saves a pending action. Returns the summary to show. |
| `prepare_order_change(order_id, changes)` | propose | Same for a change to one of this customer's orders |
| `prepare_cancellation(order_id, reason)` | propose | Same for a cancellation |
| `request_human(reason)` | control | Starts a handoff |

What the LLM **cannot** do: create, change or cancel an order directly, run SQL, choose which store's data to read, read other customers' data, or change stock.

## Guardrails

| Layer | Checks | When a check fails |
|---|---|---|
| Input | Message length and messages per minute per customer. Prompt-injection patterns, plus a short LLM classification (normal, out of scope, injection, abuse). Unsupported media types. | Polite refusal or redirect. Repeated abuse is handed to the owner. |
| Tool | Only registered tools can run. Every argument is validated with Pydantic. Ids must belong to this store (row-level security) and, for orders, to this customer. Quantity limits apply. Write tools only propose. | The error goes back to the LLM as the tool result. |
| Output | Every price, quantity, total and order number in the reply must match a tool result from this run. No promises outside the store's policies (discounts, delivery dates, refunds). No system prompt text or other customers' data. Length and language checks. | Regenerate once with the reason. If it fails again, send a safe fallback and hand off. |
| Backend | Services re-check stock, prices, order status, store and confirmation whatever the agent says. | The operation is refused and the agent is told why. |

Customer text always goes into the prompt as quoted data, never merged into the instructions.

## Knowledge retrieval (RAG)

```mermaid
flowchart LR
    subgraph ingest["When the owner saves a policy or FAQ"]
        doc["knowledge_documents"] --> chunk["Split into chunks<br/>about 500 tokens, with overlap"]
        chunk --> embed["Embedding model"]
        embed --> vec[("knowledge_chunks<br/>text + vector")]
    end
    subgraph query["When the agent calls search_knowledge"]
        q["Customer question"] --> qe["Embedding model"]
        qe --> search["Top-k cosine search<br/>this store only"]
        search --> ctx["Passages + source titles<br/>to the LLM"]
    end
    vec -.-> search
```

- **RAG holds:** shipping policy, return and exchange policy, FAQs, and other store text the owner writes in the dashboard.
- **RAG never holds:** prices, stock, orders or anything else that changes often (SRS §5.3).
- **Store facts with a fixed shape** (working hours, address, contact) come from the `stores` table through `get_store_info`, not from RAG.
- Vectors are stored in PostgreSQL with pgvector and an HNSW index. Row-level security limits every search to the current store.
- Re-embedding runs as a worker job whenever a document is saved.

## Models

| Model | Choice | Notes |
|---|---|---|
| Chat | Qwen instruct (candidate). Size decided by the tests below. | Must call tools reliably in the customers' language. Low temperature (about 0.2), capped reply length and timeouts. |
| Embeddings | A multilingual embedding model (for example bge-m3 or Qwen3-Embedding) | The vector size is fixed by the chosen model. Changing models means re-embedding all chunks. |

Both are reached through an OpenAI-compatible API (`LLM_BASE_URL`, `LLM_MODEL`), so vLLM, Ollama or another model is a configuration change.

## Testing the agent

The SRS says the final model is chosen after testing, so we keep a fixed set of scripted conversations (`backend/tests/agent_eval/`) and run them through the Playground channel against each candidate model:

- product questions, comparisons and availability;
- complete orders, changes and cancellations;
- policy questions answered from RAG;
- prompt-injection and off-topic attempts;
- cases that must end in a handoff.

We measure: correct tool chosen, invented prices or stock (must be zero), orders created only after confirmation, handoff when expected, and response time.
