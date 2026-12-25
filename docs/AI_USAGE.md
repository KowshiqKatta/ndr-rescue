# AI usage and verification log

AI assistance was used during the build to explain software engineering fundamentals, design the state machine and data model, review/refactor Python code, generate initial test cases, create dashboard/chat UI code, debug observed integration errors, and draft documentation. AI tools are permitted by the round-two brief.

Verification and corrections performed during the build:
- Developer ran sandbox pagination and lost-acknowledgement/idempotency exercises; repeated write with same key did not add a second shipment timeline event.
- Developer ran the local FastAPI services, live evaluator-shaped chat conversations and dashboard.
- Live tests exposed a cancellation intent ambiguity; a deterministic explicit refusal rule was added and retested successfully.
- Sandbox read-back showed PREPAID_PENDING and PAYMENT_LINK_SENT, correcting the original verifier's overly narrow PREPAID expectation.
- STOP followed by HELLO returned no reply locally. The deployed UI disabled customer input after STOP. An independent TMS read confirmed opted_out=True and CUSTOMER_OPTED_OUT.
- AI assisted with the automated tests and preliminary verification. The developer subsequently ran all 25 tests twice in the actual Windows project environment; both runs passed.
- AI-assisted preliminary evaluation matched 55 supplied address examples using the local parser, not a full end-to-end evaluation. Deployed address correction and masked dashboard history were subsequently reviewed.
- The developer deployed the application to Railway and manually verified reattempt scheduling, prepaid initiation, address correction, opt-out, human takeover and persistent conversation history.

- Regression testing exposed missing weekday and written-date interpretation. AI suggested a targeted local extraction approach; the developer applied, deployed and retested it successfully.
- AI also helped diagnose the SQLite volume path mismatch. The developer corrected the mount configuration and verified persistence across redeployment.
- The developer's final basic repository scan passed across 42 tracked paths and 54 historical objects. This does not guarantee that every possible secret is absent.

Production ROI measurement has not been performed. Do not publish credentials, customer PII, raw datasets or database files.

- AI-assisted review identified a shipment-level timeline improvement. The developer implemented and tested aggregation across NDRs with tenant isolation. All 26 automated tests passed in 1.700 seconds.


- AI assisted implementation of the isolated corpus evaluator with token-usage
  cost estimation, brand policy validation and a single-attempt, test-only
  Twilio escalation after the one reminder. The assistant ran all 34 offline
  regression tests successfully in the development workspace. The developer
  verified native Hindi and Tamil rescheduling live. The developer then ran all
  34 tests successfully in 3.213 seconds and a full real-model 300-case replay:
  294 correct (98.0%), 180 correct verified rescue actions, and estimated model
  cost ₹1.10096. The deployed no-reply workflow triggered a real call to the
  developer’s verified test phone, which rang and was declined. Playback was not
  verified. AI assisted with the resulting evidence summary and limitations in
  [EVALUATION.md](EVALUATION.md); no raw dataset or private identifiers were published.
