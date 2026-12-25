# AI usage and verification log

AI assistance was used during the build to explain software engineering fundamentals, design the state machine and data model, review/refactor Python code, generate initial test cases, create dashboard/chat UI code, debug observed integration errors, and draft documentation. AI tools are permitted by the round-two brief.

Verification and corrections performed during the build:
- Developer ran sandbox pagination and lost-acknowledgement/idempotency exercises; repeated write with same key did not add a second shipment timeline event.
- Developer ran the local FastAPI services, live evaluator-shaped chat conversations and dashboard.
- Live tests exposed a cancellation intent ambiguity; a deterministic explicit refusal rule was added and retested successfully.
- Sandbox read-back showed PREPAID_PENDING and PAYMENT_LINK_SENT, correcting the original verifier's overly narrow PREPAID expectation.
- STOP followed by HELLO returned no reply locally. Remote opted_out verification must still be recorded if not already tested.
- Assistant ran 25 offline tests using fake TMS and mocked intent classification, including an import-only shim where the assistant environment lacked the user's SDK/rate-limiter source; the developer should rerun these tests in the actual project.
- Assistant matched 55 supplied address cases using the local parser, not full end-to-end evaluation. Live PIN/address write-back remains to be verified before claiming a pass.
- The developer visually examined the local dashboard with real conversation records. Public deployment and persistence verification are still required.

Review this record, add your own test outputs/decisions and adjust claims before submission. Do not publish credentials, database files, raw customer datasets, chat transcripts with PII or API responses containing personal information.
