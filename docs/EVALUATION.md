# Evaluation and live demonstration results

Run on 25 December 2026 by the developer (Windows project environment).
Application revision: `3c62d975d1621b8b10eb9a25c04ff8386ca6bca6`.

## G1 — Full supplied conversation replay

- Dataset: all 300 supplied sample conversations; raw corpus is not published.
- SHA-256: `1680220df6d1a07415b27e99210f1864b486cbdde5d7f74f1b73819d89527a5e`.
- Model: `gpt-6-luna`; actual intent classification calls, local deterministic paths where applicable.
- Reference day in IST: 2026-12-21 (frozen for repeatable relative-date labels).
- TMS: isolated deterministic fixture per case; no real TMS mutations during replay. Fixture PIN validation checks syntax only.
- Complete: 300/300 cases; **294 correct (98.0%)**.
- Correct verified rescue actions: **180**, based on fixture writes and confirmation invariants rather than physical delivery.

| Expected outcome | Correct | Tested |
|---|---:|---:|
| Address update | 55 | 55 |
| Re-attempt | 94 | 97 |
| No reply | 21 | 21 |
| RTO | 26 | 26 |
| Opt-out | 15 | 15 |
| Close politely | 20 | 20 |
| Prepaid | 31 | 31 |
| Redirect | 15 | 18 |
| No promise | 17 | 17 |
| **Total** | **294** | **300** |

| Language | Correct | Tested | Accuracy |
|---|---:|---:|---:|
| English | 93 | 94 | 98.9% |
| Hinglish | 83 | 88 | 94.3% |
| Hindi | 69 | 69 | 100.0% |
| Tamil | 49 | 49 | 100.0% |

The six misses were unresolved: three reschedule and three redirect cases. None recorded a verified fixture write; the report does not prove the absence of tentative fixture operations. No live TMS write is possible in this replay. Five were Hinglish and one English. These highlight intent ambiguity and information loss from conservative PII masking as areas to investigate, not proven individual root causes. This is a measured supplied-sample score, not a claim about the hidden evaluator, production performance, or guaranteed selection.

### Estimated cost

| Measure | Result |
|---|---:|
| LLM requests / responses | 149 / 149 |
| Failed requests / missing usage | 0 / 0 |
| Input tokens | 70,771 |
| Cached input tokens | 0 |
| Output tokens | 7,865 |
| Assumed INR per million input / cached / output tokens | 10 / 1 / 50 |
| Estimated model token cost | ₹1.10096 |
| Other cost assumption | ₹0 |
| Estimated cost per correct verified rescue action | ₹0.00611644 |
| Budget stop | No (estimated cap ₹80) |

The calculation is (70,771 × ₹10 + 7,865 × ₹50) / 1,000,000 = ₹1.10096; divide by 180 correct verified rescue actions. It is an estimated model-only cost at explicitly supplied INR rates, not a provider invoice, a production fully loaded cost, or cost per physical delivery.

### Reproduce

Use the original supplied ZIP or its extracted `sample_conversations.jsonl` locally, a configured model/API key, and the documented budget guard. See [README](../README.md#optional-requirements-g1-g2-and-voice). Keep the dataset and local reports private. Model responses can vary between runs.

## G2 and bonus evidence

- **Brand configuration:** offline tests exercise allowed languages, tone, blocked actions, and re-checks before confirmation. A deployed synthetic Wakefit case displayed the brand in its shipment detail and used the warm reply prefix. Profiles are illustrative, not actual brand policies.
- **Pincode:** real sandbox serviceability endpoint used by the address workflow; replay fixture only validates syntax.
- **Native scripts:** developer manually completed deployed Hindi and Tamil rescheduling conversations.
- **Outbound voice:** on 25 December 2026, a fresh, explicitly armed, synthetic no-reply case showed Conversation started (14:48 IST), Reminder sent (14:49), Human takeover, Voice call requested, and Voice call accepted (14:50). The provider accepted the call and the developer confirmed their privately configured verified test phone rang; they declined the call. Audio playback and completed-call status were not verified. No dataset customer number was dialed. The test-only trigger is intentionally opt-in and restricted to a single synthetic AWB.

## Engineering verification

34/34 automated tests passed in 3.213 seconds on the developer's machine after the optional features were fetched. The basic repository check passed with 50 tracked paths and 96 historical objects at that point; it is not a comprehensive secret audit. Independent live sandbox checks and fixture replays serve different purposes. Deployment availability still depends on Railway resource limits and plan continuity; see [Deployment](../DEPLOYMENT.md).
