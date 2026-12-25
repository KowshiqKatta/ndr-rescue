# Discovery note — Dellivery NDR rescue pilot

## Users and current workflow

Dellivery handles failed first-attempt COD deliveries via a 40-person NDR desk using spreadsheets and manual calls. The client brief reports an 18% first-attempt COD failure rate, contact with only about 35% of NDR customers, and ₹150–₹200 in two-way freight per RTO. The pilot aims to intervene before the next delivery decision, not merely answer logistics questions.

Primary users:
- **Customer:** needs clear, multilingual options after a failed attempt, without being pressured.
- **NDR operations executive:** needs a prioritized case list, conversation details and manual takeover.
- **TMS/courier system:** needs correct, deduplicated delivery instructions.
- **Ops head/brand:** needs visibility into outcomes, RTO reduction and cost.

Current flow: failed delivery → NDR in TMS → spreadsheet/manual call → customer decision → TMS update or RTO. The pilot substitutes a chat-assisted route with explicit confirmation and a human escalation path.

## In scope and acceptance

1. Poll the paginated authenticated TMS feed; isolate tenant+NDR identifiers, retry transient failures with backoff and rate-limit every request.
2. Start a reason-specific conversation in English, Hinglish, Hindi or Tamil. Collect a delivery slot, corrected address, prepaid request or refusal; obtain confirmation. Respect permitted IST dates, validate PIN serviceability, and send at most one reminder.
3. Persist actions before writes; replay a stable idempotency key on network retries and verify shipment state. Record outcomes and timeline; route uncertain writes to operations.
4. Simulated chat, filtered operations dashboard, human takeover, approved manual replies and operational metrics.
5. Mask customer data in LLM inputs/history, avoid unauthorized promises, immediately honor STOP locally and synchronize it with TMS.

Out of scope: actual WhatsApp Business or SMS provider integration, collecting money, production courier routing, refund/discount authorization, outbound voice, predictive RTO scoring, and measuring physical delivery outcomes the sandbox cannot observe. Robust free-form address extraction and production-grade identity/access, recovery and throughput are follow-up work.

## Success and instrumentation

Client four-week targets (not measured pilot results):
- Contact NDR customer within 30 minutes.
- Reduce RTO rate from 31% to below 24%.
- Reattempt success above 70%.
- Median time to resolution below 2 hours.
- Target cost per rescued shipment ≤ ₹10 from the kickoff.

Dashboard measures NDR-level opening messages, terminal resolutions, verified rescue actions and median elapsed time. Rescue action rate = NDR conversations with a verified reattempt/address correction/prepaid initiation divided by contacted NDR conversations. This is a proxy, not RTO reduction or actual successful delivery. RTO rate requires delivered/returned shipment outcomes and an eligible shipment denominator; true reattempt success requires subsequent delivery results. Cost per true rescue needs token usage, messaging charges, hosting, human escalation costs and actual delivery outcomes. Record baseline and pilot cohorts consistently.

## Risk and mitigation

- **Lost acknowledgement/double booking:** persistent action identity, TMS idempotency header and read-back; never blindly retry uncertainty with a new key.
- **Rate cap/outages:** shared per-key limiter, 429 Retry-After/backoff, bounded polling, cursor, dedupe and operational handoff. A 2,000-event seeded backlog plus per-shipment reads cannot be contacted in 30 minutes at 30 requests/min; a production system would prioritize fresh events and employ reliable notifications.
- **Privacy/unsafe model behavior:** conservative vocabulary masking, local address parser, explicit confirmation, deterministic STOP and no-promise handling; restrict demo operations to the sandbox tenant.
- **Incorrect customer intent or invalid data:** structured output, business validation, confirmation, PIN check and human escalation. Native-language/edge-case accuracy remains a measurement task.
- **Free-host limits/availability:** persistent disk, one process, health check and usage monitoring; do not claim an always-on SLA on a free tier.

Sources: supplied client brief, kickoff transcript, pilot dataset and round-two statement.
