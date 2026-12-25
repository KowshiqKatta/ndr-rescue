# NDR Rescue architecture

## Design overview

One FastAPI application hosts the demo customer chat, authenticated operations dashboard, exact evaluation endpoints, and the background polling/reminder tasks. SQLite is the persistent orchestration store. A TMS client owns HTTP transport; OpenAI is used for typed intent inference, not arbitrary tool execution. All real writes target the provided sandbox.

```mermaid
flowchart TD
    TMS[Mock TMS sandbox] --> P[Paginated poller]
    Eval[Evaluator API] --> Start[Start conversation]
    P --> Start
    Start --> DB[(SQLite)]
    Start --> Chat[Customer web chat]
    Chat --> A[Conversation orchestrator]
    Eval --> A
    A --> Mask[PII masking and local rules]
    Mask --> LLM[Structured intent classifier]
    Mask --> Rules[Local address and safety rules]
    LLM --> A
    Rules --> A
    A --> Gate[Validation and confirmation]
    Gate --> Persist[Persist action and idempotency key]
    Persist --> Client[TMS client: limiter, retries, backoff]
    Client --> TMS
    TMS --> Verify[Read back shipment]
    Verify --> DB
    DB --> Ops[Operations dashboard]
    Ops --> A
    DB --> Reminder[One reminder and handoff]
    Reminder --> DB
```

The evaluator creates a conversation with `POST /api/eval/conversations` and the supplied key/AWB. Follow-up messages use `POST /api/eval/conversations/{id}/messages`. The key used for that conversation is encrypted at rest using Fernet, with a stable secret provided through the environment. The public demo chat only exposes a random conversation capability ID belonging to the configured demo tenant. Operations endpoints require HTTP Basic auth over HTTPS; no evaluation tenant data is listed.

## Modules

| File | Responsibility |
|---|---|
| app/main.py | FastAPI lifecycle, evaluation hooks, router, worker tasks |
| app/tms/client.py | Authenticated paginated reads, retries, stable idempotent writes |
| app/tms/rate_limiter.py | One-process per-key rate limit |
| app/conversations.py | Multilingual opening templates, encrypted tenant credentials, deduplicated conversation creation |
| app/llm.py | Typed intent classification, privacy vocabulary, local explicit calendar-date extraction, OpenAI structured response |
| app/agent.py | State machine, confirmation, action persistence, local rules, write verification |
| app/address.py | Local structured address/PIN parsing |
| app/action_executor.py | Dispatch supported TMS operations and verify observed effects |
| app/poller.py | Persistent page cursor, bounded feed ingestion, dedupe and opt-out checks |
| app/reminders.py | Inactivity worker; at most one reminder, then handoff |
| app/ops.py | Tenant-scoped dashboard API, customer chat, takeover/manual reply |
| app/web/ | Dashboard and messaging interfaces |

## State and controls

```mermaid
stateDiagram-v2
    [*] --> COLLECTING_DETAILS
    COLLECTING_DETAILS --> AWAITING_CONFIRMATION: valid proposal
    AWAITING_CONFIRMATION --> COLLECTING_DETAILS: reject or correct
    AWAITING_CONFIRMATION --> WRITE_PENDING: explicit confirmation
    WRITE_PENDING --> RESOLVED: remote effect verified
    WRITE_PENDING --> HUMAN_TAKEOVER: unknown outcome
    COLLECTING_DETAILS --> HUMAN_TAKEOVER: reminder then no reply
    AWAITING_CONFIRMATION --> HUMAN_TAKEOVER: reminder then no reply
    COLLECTING_DETAILS --> CLOSED: abuse
    COLLECTING_DETAILS --> OPTED_OUT: STOP
    AWAITING_CONFIRMATION --> OPTED_OUT: STOP
    RESOLVED --> OPTED_OUT: STOP
    HUMAN_TAKEOVER --> OPTED_OUT: STOP
```

STOP is handled before ordinary terminal-state checks; local shipment-scoped suppression precedes remote opt-out writes. No further automated or manual chat reply occurs for suppressed shipments. Never promise discounts, refunds or free delivery. Reattempt dates are today through +3 days in IST, excluding Sundays; slots are morning, afternoon, evening. Address parsing and PIN lookup are local/backend operations. An address confirmation can be shown in the customer's current tab but is redacted from stored conversation messages. Prepaid initiation expects PREPAID_PENDING plus PAYMENT_LINK_SENT, not completed payment.

## Data model and isolation

| Table | Key / important fields |
|---|---|
| conversations | id; tenant_scope, ndr_id, awb, language, state, pending_action; UNIQUE(tenant_scope, ndr_id) |
| messages | id, conversation_id, role, masked content, timestamps |
| actions | idempotency_key, conversation_id, source_message_id, action_type, payload_json, status; unique source/action |
| timeline_events | id, conversation_id, event_type, details, timestamps |
| tenant_credentials | tenant_scope, encrypted_api_key |
| shipment_optouts | PRIMARY KEY(tenant_scope, awb) |
| poll_cursor | tenant_scope, next_page, per_page, synced_at |

The tenant scope derives from a hash of the sandbox key. One shipment may have multiple NDRs; it is not assumed that AWB uniquely identifies an NDR. Credential ciphertext is never returned by UI APIs. Pending/action payloads can contain necessary address data inside the trusted database; it must not be committed or exposed. The masking strategy reduces privacy exposure but is not a mathematical guarantee of anonymization.

## Reliability sequence

1. Save proposal without writing to TMS.
2. On explicit confirmation, create action and commit PENDING/idempotency identity.
3. Write with the same key across transport retries.
4. Independently read shipment to verify outcome (including lost response).
5. Store SUCCESS + resolution, or UNKNOWN + handoff. Never generate another key to blindly retry uncertain writes.
6. For a process crash while PENDING, preserve state for review; automatic crash reconciliation is not implemented.

## Trade-offs

- SQLite plus single Uvicorn worker is simple and does not require paid database services. Shared process locks serialize operations by shipment. Multiple workers/replicas require distributed coordination and a durable job system.
- Fixed templates and deterministic validation constrain promises and reduce model dependency; local address parsing intentionally favors structured fields rather than guessing. It may ask for clarification on novel input.
- Polling is mandated by the unreliable webhook. Per-shipment opt-out checks cost TMS requests; initial seeded backlog is slower than the 30-minute target. A production service would use priority queues and webhook hints with periodic reconciliation.
- A simulated web chat avoids WhatsApp provider credentials/cost. Manual replies use approved localized templates. A production channel needs verified customer identity and consent management.
- Free hosting can sleep, exhaust quota, or experience cold starts. A restart does not erase SQLite when a persistent volume is mounted and the same credential secret is retained.
- Metrics represent verified rescue actions, not actual delivery success. Physical outcome feeds and token-cost instrumentation are needed for real ROI measurement.

## Lessons from live deployment

- A relative SQLite path initially pointed to ephemeral container storage. Setting NDR_DB_PATH=/data/ndr_rescue.db to match the persistent volume fixed conversation loss across redeployments.
- Conservative masking initially removed weekday names and explicit calendar dates. Weekday support and local date extraction improved scheduling without allowing arbitrary customer numbers into LLM inputs.
- The backend still validates the requested date and requires customer confirmation before executing a write.
- Privacy masking can over-redact harmless words. It reduces disclosure risk but is not complete anonymization.
- Human takeover, operator replies and remote opt-out were verified during the deployed sandbox tests.

The shipment timeline aggregates locally recorded events across all NDR conversations for the same tenant and AWB, while conversation messages remain individually scoped.


## Optional capabilities

- **Evaluation:** private pack replay, a context-local reference date and token
  collector, one isolated SQLite file and TMS fixture per conversation,
  expected-label scoring after execution, aggregate report without PII. API
  classification remains real; the TMS fixture deliberately makes no live
  writes. No claim of production delivery outcomes or actual billed cost.
- **Brand configuration:** persisted brand metadata, validated default and
  named profiles, controlled localized courtesy templates, allowed-language
  fallback and action gates before proposal and again before write. STOP
  bypasses brand limits. Old records backfill brand as polling revisits them.
- **Voice:** after reminder and no-reply handoff commits, the worker checks the
  explicit test AWB, demo tenant, no customer reply, local/remote opt-out and
  durable request marker. Then it sends a single request to Twilio; no blind
  retries after a lost acknowledgement. Only the opted-in configured test
  recipient is dialed; no seeded telephone number is used.
