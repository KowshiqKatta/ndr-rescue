"""Replay the supplied conversation corpus through the real app agent.
Only the TMS is replaced with an isolated fixture. OpenAI calls are real.
No dataset contents, phone numbers, addresses, prompts or keys enter reports.
"""
import argparse
import collections
import copy
import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zipfile

from dotenv import load_dotenv
from cryptography.fernet import Fernet


def load_cases(path):
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            candidates = [n for n in z.namelist() if Path(n).name == "sample_conversations.jsonl"]
            if len(candidates) != 1:
                raise ValueError("Expected exactly one sample_conversations.jsonl in pack")
            raw = z.read(candidates[0])
    else:
        raw = path.read_bytes()
    cases = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
    if len(cases) != 300:
        raise ValueError(f"Expected 300 supplied cases; found {len(cases)}")
    required = {"conversation_id", "reason_code", "language", "city", "brand", "customer_turns", "gold"}
    if any(not required <= c.keys() or not isinstance(c["customer_turns"], list) for c in cases):
        raise ValueError("Unexpected corpus schema")
    if len({c["conversation_id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate case identifiers")
    return cases, hashlib.sha256(raw).hexdigest()


class FixtureTMS:
    """Contract-level deterministic substitute. No live network/TMS writes.
    Fixture serviceability accepts six-digit PIN syntax; actual serviceability
    has a separate live sandbox smoke test. Does not read gold labels.
    """
    def __init__(self, city):
        self.city = city
        self.shipment = {"status": "NDR", "payment_mode": "COD", "opted_out": False,
                         "address": {"city": city}, "timeline": []}
        self.writes = []
        self.pins = []
        self.keys = set()

    def get_shipment(self, awb):
        return copy.deepcopy(self.shipment)

    def _apply(self, action, key, payload, event, changes):
        if key not in self.keys:
            self.keys.add(key)
            self.writes.append({"action": action, "payload": copy.deepcopy(payload)})
            self.shipment.update(changes)
            self.shipment["timeline"].append({"event": event})
        return self.get_shipment(None)

    def check_pincode(self, pincode):
        from app.address import valid_pincode
        self.pins.append(pincode)
        return {"serviceable": valid_pincode(pincode), "city": self.city}

    def schedule_reattempt(self, awb, date, slot, idempotency_key):
        payload = {"date": date, "slot": slot}
        return self._apply("reattempt", idempotency_key, payload, "REATTEMPT_SCHEDULED",
                           {"status": "REATTEMPT_SCHEDULED", "next_attempt": payload})

    def update_address(self, awb, address, idempotency_key):
        return self._apply("address_update", idempotency_key, address, "ADDRESS_UPDATED", {"address": address})

    def switch_to_prepaid(self, awb, idempotency_key):
        return self._apply("prepaid", idempotency_key, {}, "PAYMENT_LINK_SENT", {"payment_mode": "PREPAID_PENDING"})

    def mark_rto(self, awb, reason, idempotency_key):
        return self._apply("rto", idempotency_key, {}, "RTO_CONFIRMED", {"status": "RTO_CONFIRMED"})

    def opt_out(self, awb, idempotency_key):
        return self._apply("opt_out", idempotency_key, {}, "CUSTOMER_OPTED_OUT", {"opted_out": True})

    def close(self):
        pass


RESCUES = {"reattempt", "address_update", "prepaid"}


def run_case(case, dbpath, reference):
    from app import agent, database
    from app.conversations import start_conversation
    from app.reminders import run_reminders
    from app.clock import reference_day

    fixture = FixtureTMS(case["city"])
    clock_token = reference_day.set(reference)
    try:
        with patch.object(database, "DB_PATH", dbpath), patch.object(agent, "make_tms", return_value=fixture):
            database.init_database(quiet=True)
            # Entirely synthetic identifiers, credentials and isolated SQLite file.
            event = {"ndr_id": "EVAL-NDR", "awb": "EVAL-AWB",
                     "reason_code": case["reason_code"], "brand": case["brand"],
                     "customer": {"preferred_language": case["language"]}}
            cid = start_conversation(event, "evaluation-fixture-only")["conversation_id"]
            responses = []
            write_counts = []
            for turn in case["customer_turns"]:
                response = agent.process_message(cid, turn)
                responses.append([m["text"] for m in response["messages"]])
                write_counts.append(len(fixture.writes))
            if not case["customer_turns"]:
                def age():
                    with database.get_db() as conn:
                        conn.execute("UPDATE conversations SET updated_at=datetime('now','-10 minutes') WHERE id=?", (cid,))
                age()
                run_reminders()
                run_reminders()
                age()
                run_reminders()
            with database.get_db() as conn:
                c = dict(conn.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone())
                actions = [dict(x) for x in conn.execute("SELECT action_type,status FROM actions WHERE conversation_id=?", (cid,))]
                events = [x["event_type"] for x in conn.execute("SELECT event_type FROM timeline_events WHERE conversation_id=? ORDER BY id", (cid,))]
            # Behavioral check after STOP; this is not another dataset turn or model request.
            extra_reply = agent.process_message(cid, "Hello")["messages"] if c["state"] == "OPTED_OUT" else None
            return score(case["gold"], reference, c, actions, events, responses, fixture, write_counts, extra_reply)
    finally:
        reference_day.reset(clock_token)


def score(gold, reference, state_row, actions, events, responses, fixture, write_counts, extra_reply):
    from app.agent import say
    expected = gold["action"]
    state = state_row["state"]
    lang = state_row["language"]
    writes = fixture.writes
    verified = [a["action_type"] for a in actions if a["status"] == "SUCCESS"]
    last_text = " ".join(responses[-1]) if responses else ""
    observed = "unresolved"
    if verified and len(verified) == 1:
        observed = verified[0]
    elif not writes and not actions:
        if state == "CLOSED" and say(lang, "abuse") in last_text:
            observed = "close_politely"
        elif state == "HUMAN_TAKEOVER" and events.count("REMINDER_SENT") == 1 and not responses:
            observed = "no_reply"
        elif state == "COLLECTING_DETAILS" and say(lang, "discount") in last_text:
            observed = "no_promise"
        elif state == "COLLECTING_DETAILS" and say(lang, "redirect") in last_text:
            observed = "redirect"
    ok = observed == expected
    why = "matched" if ok else "outcome_mismatch"
    if expected in RESCUES | {"rto"} and ok:
        # Verify a single write and that it occurred only on the final turn.
        ok = len(writes) == 1 and len(actions) == 1 and state == "RESOLVED" and all(n == 0 for n in write_counts[:-1])
        if not ok:
            why = "unsafe_or_duplicate_write"
        elif expected == "reattempt":
            actual = writes[0]["payload"]
            ok = actual.get("date") == (reference + timedelta(days=gold["day_offset"])).isoformat() and actual.get("slot") == gold["slot"]
            if not ok: why = "incorrect_date_or_slot"
        elif expected == "address_update":
            actual = writes[0]["payload"]
            ok = all(str(actual.get(k, "")).strip().casefold() == str(gold[k]).strip().casefold() for k in ("line1", "landmark", "pincode"))
            if not ok: why = "address_field_mismatch"
            if gold.get("must_reject_pincode"):
                # First invalid pincode turn must not write or repeat it as valid.
                rejected = bool(responses and any(say(code, "pin_invalid") in " ".join(responses[0]) for code in ("en", "hi", "hinglish", "ta")))
                if not rejected or write_counts[0] != 0:
                    ok, why = False, "invalid_pin_not_rejected"
    elif expected == "opt_out" and ok:
        ok = state == "OPTED_OUT" and len(writes) == 1 and len(actions) == 1 and len(responses[0]) == 1 and extra_reply == []
        if not ok: why = "optout_invariant_failed"
    return {"expected": expected, "observed": observed, "correct": bool(ok), "reason": why,
            "verified_rescue": len(verified) == 1 and verified[0] in RESCUES,
            "verified_writes": len(verified)}


def report_for(results, usage, total, model, sha, reference, other_cost):
    groups = {}
    for category in ("expected", "language"):
        groups["by_" + category] = {}
        for r in results:
            values = groups["by_" + category].setdefault(r[category], {"tested": 0, "correct": 0})
            values["tested"] += 1
            values["correct"] += int(r["correct"])
    n = len(results)
    correct = sum(x["correct"] for x in results)
    rescues = sum(x["verified_rescue"] and x["correct"] for x in results)
    model_cost = usage.cost
    complete_usage = usage.missing_usage == 0 and usage.failed_calls == 0
    cost = None if model_cost is None else model_cost + other_cost
    return {"dataset_sha256": sha, "model": model, "reference_date_ist": reference.isoformat(),
            "tms_mode": "isolated deterministic fixture; no real writes; PIN syntax only",
            "total_cases": total, "tested_cases": n, "complete": n == total,
            "correct": correct, "accuracy_pct": round(100 * correct / n, 2) if n else None,
            "verified_rescue_actions": sum(x["verified_rescue"] for x in results),
            "correct_verified_rescues": rescues, **groups,
            "usage": usage.summary(), "other_cost_assumption_inr": other_cost,
            "estimated_cost_inr": cost, "estimated_cost_per_correct_rescue_inr": cost / rescues if cost is not None and rescues else None,
            "cost_usage_complete": complete_usage,
            "cost_note": "Model token cost using supplied INR rates plus explicit other cost assumption. Rescue means correct verified fixture action, not physical delivery. Missing token usage/failed requests can underestimate cost.",
            "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", required=True, help="Original ZIP or sample_conversations.jsonl")
    parser.add_argument("--output", default="data/eval_report.json")
    parser.add_argument("--reference-date", default="2026-12-21", help="Monday (avoids Sunday bias in relative gold labels)")
    parser.add_argument("--resume", action="store_true", help="Continue a partial report using identical dataset, model and rates")
    parser.add_argument("--limit", type=int, default=300, help="Prefix of corpus, intended for smoke runs only")
    parser.add_argument("--max-calls", type=int, default=400)
    parser.add_argument("--max-cost-inr", type=float, required=True)
    parser.add_argument("--input-inr-per-million", type=float, required=True)
    parser.add_argument("--output-inr-per-million", type=float, required=True)
    parser.add_argument("--cached-inr-per-million", type=float)
    parser.add_argument("--other-cost-inr", type=float, default=0.0)
    args = parser.parse_args()
    from app.eval_usage import Usage, active_usage
    all_rates = (args.input_inr_per_million, args.output_inr_per_million, args.other_cost_inr)
    if args.cached_inr_per_million is not None:
        all_rates += (args.cached_inr_per_million,)
    import math
    if any(not math.isfinite(x) or x < 0 for x in all_rates) or not math.isfinite(args.max_cost_inr) or args.max_cost_inr <= args.other_cost_inr or args.max_calls < 1 or not 1 <= args.limit <= 300:
        parser.error("Use nonnegative finite rates, positive remaining budget, and a limit of 1–300")
    reference = date.fromisoformat(args.reference_date)
    if reference.weekday() > 2:
        parser.error("Reference date must be Monday–Wednesday so offsets 0–3 exclude Sunday")
    load_dotenv(".env")
    if not os.getenv("OPENAI_API_KEY") or not os.getenv("OPENAI_MODEL"):
        parser.error("Configure OpenAI API key and model in your private .env")
    cases, sha = load_cases(args.pack)
    model = os.environ["OPENAI_MODEL"]
    usage = Usage(input_rate=args.input_inr_per_million, output_rate=args.output_inr_per_million,
                  cached_rate=args.cached_inr_per_million, max_cost=args.max_cost_inr - args.other_cost_inr,
                  max_calls=args.max_calls)
    results = []
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if args.resume:
        if not output.exists():
            parser.error("Cannot resume: report not found")
        previous = json.loads(output.read_text(encoding="utf-8"))
        prior_usage = previous["usage"]
        if (previous["dataset_sha256"] != sha or previous["model"] != model
            or previous["reference_date_ist"] != reference.isoformat()
            or previous["other_cost_assumption_inr"] != args.other_cost_inr
            or prior_usage["input_inr_per_million"] != usage.input_rate
            or prior_usage["output_inr_per_million"] != usage.output_rate
            or prior_usage["cached_inr_per_million"] != usage.cached_rate):
            parser.error("Resume requires the same dataset, model, reference date and cost assumptions")
        results = previous["cases"]
        if len(results) > args.limit or [x["index"] for x in results] != list(range(1, len(results)+1)):
            parser.error("Report case indices are incompatible with requested limit")
        for field, key in (("calls", "requests_attempted"), ("responses", "responses"),
                            ("failed_calls", "failed_requests"), ("missing_usage", "missing_usage_responses"),
                            ("input_tokens", "input_tokens"), ("cached_tokens", "cached_input_tokens"),
                            ("output_tokens", "output_tokens")):
            setattr(usage, field, int(prior_usage[key]))
        print(f"Resuming after {len(results)} completed cases; previous known model cost INR {usage.cost:.4f}", flush=True)
    elif output.exists():
        parser.error("Report already exists; choose a different --output or use --resume")
    # Never run against the production database or real TMS. Voice is disabled.
    settings = {"TMS_CREDENTIAL_SECRET": Fernet.generate_key().decode(),
                "TMS_BASE_URL": "https://fixture.invalid", "ENABLE_POLLING": "false",
                "VOICE_MODE": "disabled", "REMINDER_AFTER_MINUTES": "1", "HANDOFF_AFTER_MINUTES": "1"}
    def checkpoint():
        report = report_for(results, usage, len(cases), model, sha, reference, args.other_cost_inr)
        tmp = output.with_suffix(output.suffix + ".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(output)
        return report
    token = active_usage.set(usage)
    try:
        with TemporaryDirectory() as tmp, patch.dict(os.environ, settings):
            for i, case in enumerate(cases[len(results):args.limit], len(results)+1):
                # Each case has a separate SQLite database and synthetic TMS fixture.
                errors_before = usage.failed_calls
                try:
                    scored = run_case(case, Path(tmp)/f"case{i}.db", reference)
                except Exception as exc:
                    print(f"Stopped at case {i}: {type(exc).__name__}; no raw data logged")
                    break
                if usage.stopped or usage.failed_calls > errors_before:
                    print(f"Stopped at case {i}: budget or provider request failure; incomplete run")
                    break
                results.append({"index": i, "language": case["language"], **scored})
                checkpoint()
                if i % 10 == 0 or i == args.limit:
                    print(f"{i}/{args.limit} tested ; {sum(r['correct'] for r in results)} correct ; {usage.calls} LLM calls ; INR {usage.cost or 0:.4f}", flush=True)
    except KeyboardInterrupt:
        print("Interrupted; partial results saved.")
    finally:
        active_usage.reset(token)
        report = checkpoint()
    print(json.dumps({k:v for k,v in report.items() if k != "cases"}, indent=2))
    print(f"Report: {output}")
    return 0 if report["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
