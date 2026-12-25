# NDR Rescue — Dellivery delivery exception assistant

Forward Deployed Engineer build project for AccioJob India AI Open Round 2.
A multilingual, sandbox-integrated assistant for recovering failed deliveries using a web messaging interface, explicit customer confirmation and an operations console.

> **Live demo:** [Operations dashboard](https://ndr-rescue-production-aa087eb4.up.railway.app/ops) | [API documentation](https://ndr-rescue-production-aa087eb4.up.railway.app/docs) | [Health check](https://ndr-rescue-production-aa087eb4.up.railway.app/health).

### Reviewer access

- Operations dashboard: https://ndr-rescue-production-aa087eb4.up.railway.app/ops
- Test username: ops
- Test password: Shared privately with the AccioJob evaluation team.

The login is restricted to sandbox operations.
No TMS or OpenAI API credentials are required to access the dashboard.

## What works / feature status

| Requirement | Implementation / evidence |
|---|---|
| M1 Discovery | [Discovery note](docs/discovery.md) |
| M2 TMS integration | Bearer auth, pagination, rate limiting, transient retry/backoff, stable idempotency key; live pagination and duplicate-write exercise |
| M3 Agent | Implemented multilingual intent classification, rescheduling, explicit date extraction, address correction, prepaid initiation, refusal/RTO, reminders and safety controls. |
| M4 Write-back & timeline | Live reattempt, RTO, prepaid initiation and opt-out tested against sandbox TMS; deployed address correction and dashboard write-backs reviewed. |
| M5 Operations console | Deployed dashboard with automatic polling, filters, conversation history, timeline, write-backs and verified human takeover with operator replies. |
| M6 Safety | Local masking, confirmation gates and deterministic STOP. Remote opted_out=True and CUSTOMER_OPTED_OUT event independently verified. |
| Engineering | Public Railway deployment, persistent SQLite volume, single worker, 34/34 offline tests passed and basic repository secret scan passed. |
| G1 Evaluation | [300/300 replayed, 294 correct (98%), 180 correct verified rescue actions](docs/EVALUATION.md); estimated ₹1.10096 model cost for the run |
| G2 Brand config | Validated tone, allowed languages and actions; tested enforcement before write, deployed brand display and tone |
| Bonus | Native Hindi/Tamil script, sandbox PIN serviceability and a live test-only outbound call verified to the developer’s phone (declined) |

## Stack

Python 3.14, FastAPI/Uvicorn, HTTPX, SQLite, Pydantic, OpenAI structured output, Fernet encryption, HTML/CSS/vanilla JS. No calls to seed customers or real payment collection; optional voice demo calls only a verified test recipient.

## Local setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-deploy.txt
Copy-Item .env.example .env
```

Use your sandbox tenant key and OpenAI key in .env only. Generate a unique credential encryption key once:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Paste the output into TMS_CREDENTIAL_SECRET in your own .env; keep it private and unchanged for the database's lifetime. Set OPS_USERNAME and OPS_PASSWORD. Use the model configured in your working environment. Do not regenerate the key every restart. If you already have a working .env, don't overwrite it.

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
python -m uvicorn app.main:app --reload
```

- Health: http://127.0.0.1:8000/health
- API: http://127.0.0.1:8000/docs
- Operations: http://127.0.0.1:8000/ops (configured demo login)
- Customer chat: select a conversation in operations and open its generated link.
- Create a fresh sandbox NDR with the existing `python -m app.create_test_ndr` script or use **Sync next TMS page**. Use only synthetic sandbox data.
- Start with polling disabled. After verifying manual sync, enable `ENABLE_POLLING=true`.

## Evaluator hooks

`ENABLE_EVAL=true` enables the required routes.

```http
POST /api/eval/conversations
Content-Type: application/json

{"awb":"SANDBOX_AWB","tms_api_key":"YOUR_EVALUATOR_TENANT_KEY"}
```

Response: `{"conversation_id":"...","messages":[{"text":"..."}]}`

```http
POST /api/eval/conversations/{id}/messages
Content-Type: application/json

{"text":"Please deliver tomorrow evening"}
```

Response: `{"messages":[{"text":"..."}]}`. TMS write-backs are synchronous after customer confirmation, with verification and safe handoff on uncertain outcomes. Use a valid day excluding Sunday. Keys must never be printed or committed.

## Example demonstration

1. Start a fresh unreachable shipment.
2. In the customer chat request delivery at a valid date/slot, confirm, verify the timeline/write-back.
3. Start another case, test prepaid or corrected address, verify the real TMS state.
4. For a different open case, click takeover, send a customer message and have the operator reply.
5. Send STOP in a fresh conversation; verify disabled customer input on the web UI, no subsequent automated replies and the remote opt-out flag.
6. View filtered metrics, timeline and write-backs.

## Deployment

See [deployment steps](DEPLOYMENT.md). Use a single process and a persistent SQLite volume. Build from Dockerfile using pinned direct runtime dependencies. Set environment variables through the hosting dashboard. Do not upload the local database or secrets to the public Git repository. A fresh host starts with an empty database and can import sandbox NDRs.

## Validation and limitations

On 25 December 2026, all 25 automated tests passed twice in the developer environment. After adding the shipment-level timeline regression test, all 26 tests passed in 1.700 seconds. Manual live tests additionally verified deployed workflows and persistence. The tests mock TMS and LLM in order to exercise orchestration reliably. Free-host cold starts and usage limits remain deployment risks. The web channel simulates WhatsApp; no actual outbound WhatsApp messaging is sent. Rescue action rate is a proxy, not actual completed delivery, RTO reduction, or realized savings. The local parser handles structured address forms and may require clarification for other formats. Automated pending-write reconciliation, flexible operator replies, webhook prioritization and production access control remain verification or follow-up work.

[Architecture](ARCHITECTURE.md) · [Discovery](docs/discovery.md) · [AI usage log](docs/AI_USAGE.md)

The operations console aggregates timeline events across all NDR conversations sharing the same AWB and tenant.


## Optional requirements: G1, G2 and voice

### G1 — corpus evaluation and estimated cost

Replay the original supplied 300-conversation pack through the actual agent,
using real OpenAI classification and a fresh SQLite/TMS fixture per case.
No original data is committed, no sandbox shipment is mutated, and no customer
message/address/phone is written to the evaluation report. An evaluation-only
frozen Monday makes the relative date labels reproducible. The fixture accepts
valid PIN syntax; real TMS serviceability is tested separately.
The report includes exact action/date/slot/address accuracy, per-outcome and
per-language results, token counts, estimated INR cost, rescue action count
and cost per correct verified rescue action. This is **not** actual physical
delivery success or an invoice from the model provider.

Example (PowerShell; adjust pack path and confirm your model's current rates;
rates below assume ₹100/USD and standard GPT-6 Luna prices):
```powershell
python -m scripts.evaluate --pack "C:\path\to\dellivery_pack_v1.1.zip" --max-cost-inr 80 --input-inr-per-million 10 --output-inr-per-million 50 --cached-inr-per-million 1 --output data/eval_report.json
```
Uses your configured model, real API credits and an estimated budget guard;
provider retries are disabled in evaluation. The ₹80 estimated cap leaves
headroom against a ₹100 budget, but actual FX, taxes and failed-call charging
may differ. Use `--resume` with identical arguments after a partial run.
Use `--other-cost-inr` for a known non-model expense assumption. Report data is
ignored by Git. A complete 300-case accuracy result is only claimed after a
real completed run; a partial run is explicitly identified.

### G2 — configurable brand policy

`app/brand_policies.json` includes a validated default and illustrative brand
profiles. Each profile can override `tone`, `languages` and `allowed_actions`.
Every brand inherits the default options unless overridden, including STOP
which cannot be disabled. Disallowed actions go to operations, including if
the policy changes after the customer proposal. Unsupported languages fall back
to an allowed language. The restricted demo profile is illustrative, **not** a
claim about real brands' policies. Reload configuration on process restart.
New NDRs persist the brand; old conversations are safely migrated and poll
revisits backfill missing brand metadata. The operations detail shows the brand.

### Bonus — outbound voice

The reminder worker can place **one** actual outbound call after a no-reply case
receives its single reminder and is handed off to operations. It never dials
seeded customer phone numbers. It is disabled by default and only works for
the explicitly armed demo AWB and a privately configured, provider-verified,
opted-in test number. Remote and local opt-out are checked, and an uncertain
provider response is not retried. The shipment timeline records request,
acceptance/failure/unknown. A Twilio accepted/queued status does not prove a
phone was answered; verify independently in Twilio Voice Logs and on the
recipient device. The new Twilio trial supports its pre-defined text-to-speech
template; a custom generic delivery message is optional if the account
supports it. No actual outbound marketing or arbitrary customer calling.
See [voice setup](docs/VOICE_DEMO.md).

Hindi and Tamil native-script rescheduling and the updated shipment timeline
were successfully verified on the deployed application on 25 December 2026.
The developer ran all 34 offline tests successfully (3.213 seconds) and completed
all 300 supplied conversations with the actual configured model: 294 correct
(98.0%), 180 correct verified rescue actions, estimated model-only cost ₹1.10096.
The live deployed voice escalation rang the developer’s verified phone; the
call was declined, so audio playback was not verified. See the complete
[results and limitations](docs/EVALUATION.md).
