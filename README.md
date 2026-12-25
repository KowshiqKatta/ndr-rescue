# NDR Rescue — Dellivery delivery exception assistant

Forward Deployed Engineer build project for AccioJob India AI Open Round 2.
A multilingual, sandbox-integrated assistant for recovering failed deliveries using a web messaging interface, explicit customer confirmation and an operations console.

> **Demo deployment:** Add the verified public URL here after deploying. Test login: username `ops` (or configured value); password is the limited sandbox demo password supplied to reviewers via the submission notes, not a TMS/API secret. For local testing, set your own OPS_USERNAME and OPS_PASSWORD in .env.

## What works / feature status

| Requirement | Implementation / evidence |
|---|---|
| M1 Discovery | [Discovery note](docs/discovery.md) |
| M2 TMS integration | Bearer auth, pagination, rate limiting, transient retry/backoff, stable idempotency key; live pagination and duplicate-write exercise |
| M3 Agent | Reason openings, language-specific templates, structured intent, rescheduling, prepaid, refusal/RTO, local address/PIN path, one reminder, polite closure |
| M4 Write-back & timeline | Persistent actions, read-back verification, local per-conversation event history. Live reschedule/RTO verified; prepaid pending and payment-link event observed; new verifier tested offline; live address write pending |
| M5 Operations console | Live local dashboard, filters, chat/timeline/actions, takeover and approved human replies; 25 offline tests cover core and UI API behaviors |
| M6 Safety | Masking, local address handling, strict confirmation and no unauthorized promises; local STOP followed by HELLO verified. Confirm remote opt-out flag before final claim |
| Engineering | SQLite with one worker, tests and docs, Docker deployment files; public deployment needs verification |
| Optional evaluations | 55/55 address extraction on supplied address examples (not full end-to-end/hidden evaluation); complete 300-conversation run and cost-per-rescue remain future work |

## Stack

Python 3.14, FastAPI/Uvicorn, HTTPX, SQLite, Pydantic, OpenAI structured output, Fernet encryption, HTML/CSS/vanilla JS. No real customer calls or payment collection.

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
5. Send STOP in a fresh conversation, then HELLO; verify remote opt_out and suppression.
6. View filtered metrics, timeline and write-backs.

## Deployment

See [deployment steps](DEPLOYMENT.md). Use a single process and a persistent SQLite volume. Build from Dockerfile using pinned direct runtime dependencies. Set environment variables through the hosting dashboard. Do not upload the local database or secrets to the public Git repository. A fresh host starts with an empty database and can import sandbox NDRs.

## Validation and limitations

Run tests yourself after changes, and document actual live checks. The tests mock TMS and LLM in order to exercise orchestration reliably. Free-host cold starts and usage limits remain deployment risks. The web channel simulates WhatsApp; no actual outbound messaging is sent. Rescue action rate is a proxy, not actual completed delivery, RTO reduction, or realized savings. The local parser handles structured address forms and may require clarification for other formats. Full evaluation, automated pending-write reconciliation, flexible operator replies, webhook prioritization and production access control are next steps.

[Architecture](ARCHITECTURE.md) · [Discovery](docs/discovery.md) · [AI usage log](docs/AI_USAGE.md)
