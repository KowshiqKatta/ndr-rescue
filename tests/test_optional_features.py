"""Offline tests for configurable brand policy, voice safeguards and the evaluator."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.fernet import Fernet
from app import agent, database, voice
from app.conversations import start_conversation
from app.llm import CustomerIntent
from app.eval_usage import Usage, EvaluationBudgetExceeded
from app.reminders import run_reminders
from scripts.evaluate import FixtureTMS, run_case


class OptionalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(database, "DB_PATH", Path(self.tmp.name)/"main.db"))
        self.enterContext(patch.dict(os.environ, {
            "TMS_CREDENTIAL_SECRET": Fernet.generate_key().decode(), "TMS_BASE_URL": "https://fixture.invalid",
            "TMS_API_KEY": "demo-key", "VOICE_MODE": "disabled",
            "NDR_BRAND_CONFIG": "", "REMINDER_AFTER_MINUTES": "1", "HANDOFF_AFTER_MINUTES": "1"
        }))
        database.init_database(quiet=True)
        self.tms = FixtureTMS("Bengaluru")
        self.enterContext(patch.object(agent, "make_tms", return_value=self.tms))

    def start(self, brand="", language="en", ndr="N1", awb="A1", key="demo-key"):
        return start_conversation({"ndr_id": ndr, "awb": awb, "brand": brand, "reason_code": "COD_NOT_READY",
                                   "customer": {"preferred_language": language}}, key)

    def state(self, cid):
        with database.get_db() as c:
            return dict(c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone())

    def model(self, intent, lang="en", day=None, slot=None):
        return patch.object(agent, "analyze_message", return_value=CustomerIntent(
            intent=intent, language=lang, day_offset=day, slot=slot))

    def test_brand_language_tone_and_allowed_action(self):
        result = self.start("example-restricted-demo", "ta")
        self.assertTrue(result["messages"][0]["text"].startswith("Thank you for your patience."))
        self.assertNotIn("pay online", result["messages"][0]["text"])
        cid = result["conversation_id"]
        self.assertEqual(self.state(cid)["brand"], "example-restricted-demo")
        self.assertEqual(self.state(cid)["language"], "en")
        with self.model("prepaid", "ta"):
            agent.process_message(cid, "ஆன்லைனில் செலுத்தலாமா?")
        self.assertEqual(self.state(cid)["state"], "HUMAN_TAKEOVER")
        self.assertFalse(self.tms.writes)
        agent.process_message(cid, "STOP")
        self.assertEqual(self.tms.writes[0]["action"], "opt_out")
        self.assertEqual(self.state(cid)["state"], "OPTED_OUT")

    def test_brand_rechecks_pending_confirmation(self):
        cid = self.start()["conversation_id"]
        with self.model("prepaid"):
            agent.process_message(cid, "Can I pay online?")
        self.assertEqual(self.state(cid)["state"], "AWAITING_CONFIRMATION")
        with database.get_db() as c:
            c.execute("UPDATE conversations SET brand='example-restricted-demo' WHERE id=?", (cid,))
        agent.process_message(cid, "yes")
        self.assertEqual(self.state(cid)["state"], "HUMAN_TAKEOVER")
        self.assertFalse(self.tms.writes)

    def test_brand_allows_confirmed_reschedule(self):
        cid = self.start("example-restricted-demo", "hi")["conversation_id"]
        offset = next(i for i in range(4) if agent.valid_date(agent.today_ist()+timedelta(days=i)))
        with self.model("reschedule", "hi", offset, "morning"):
            agent.process_message(cid, "कल सुबह")
        agent.process_message(cid, "हाँ")
        self.assertEqual(self.state(cid)["state"], "RESOLVED")
        self.assertEqual(self.tms.writes[0]["action"], "reattempt")

    def voice_env(self, awb="A1"):
        return patch.dict(os.environ, {
            "VOICE_MODE":"twilio", "VOICE_TEST_AWB":awb, "VOICE_TEST_TO":"+15555550100",
            "TWILIO_FROM":"+15555550101", "TWILIO_ACCOUNT_SID":"AC"+"0"*32,
            "TWILIO_AUTH_TOKEN":"unit-test-value", "VOICE_INSTRUCTIONS":"trial_template"
        })

    def age_handoff(self, cid):
        for _ in range(2):
            with database.get_db() as c:
                c.execute("UPDATE conversations SET updated_at=datetime('now','-5 minutes') WHERE id=?", (cid,))
            run_reminders()

    def test_voice_single_armed_no_reply_case(self):
        cid = self.start()["conversation_id"]
        other = self.start(ndr="N2", awb="A2")["conversation_id"]
        with self.voice_env(), patch.object(voice, "initiate_call", return_value=("CA"+"0"*32, "queued")) as call:
            self.age_handoff(cid)
            self.age_handoff(other)
            voice.maybe_voice_call(cid)
            self.assertEqual(call.call_count, 1)
            with database.get_db() as c:
                events = [r[0] for r in c.execute("SELECT event_type FROM timeline_events WHERE conversation_id=?", (cid,))]
            self.assertEqual(events.count("VOICE_CALL_REQUESTED"), 1)
            self.assertIn("VOICE_CALL_ACCEPTED", events)

    def test_voice_not_called_if_customer_replied(self):
        cid = self.start()["conversation_id"]
        with self.model("unknown"):
            agent.process_message(cid, "Hi")
        with self.voice_env(), patch.object(voice, "initiate_call") as call:
            self.age_handoff(cid)
            call.assert_not_called()

    def test_voice_remote_optout_blocks_call(self):
        cid = self.start()["conversation_id"]
        self.tms.shipment["opted_out"] = True
        with self.voice_env(), patch.object(voice, "initiate_call") as call:
            self.age_handoff(cid)
            call.assert_not_called()

    def test_evaluation_replay_actual_agent(self):
        case = {"language":"en", "city":"Bengaluru", "brand":"", "reason_code":"CUSTOMER_NOT_REACHABLE",
                "customer_turns":["Deliver tomorrow morning", "yes"],
                "gold":{"action":"reattempt","day_offset":1,"slot":"morning"}}
        with self.model("reschedule", "en", 1, "morning"):
            result = run_case(case, Path(self.tmp.name)/"evaluate.db", date(2026,12,21))
        self.assertTrue(result["correct"])
        self.assertTrue(result["verified_rescue"])
        case.update(customer_turns=[], gold={"action":"no_reply"})
        result = run_case(case, Path(self.tmp.name)/"no_reply.db", date(2026,12,21))
        self.assertTrue(result["correct"])

    def test_eval_token_cost_and_budget(self):
        usage = Usage(input_rate=10, output_rate=50, cached_rate=1, max_cost=100, max_calls=1)
        usage.before_call("system", "message", 800)
        usage.record(SimpleNamespace(usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
              input_tokens_details=SimpleNamespace(cached_tokens=100))))
        self.assertAlmostEqual(usage.cost, 0.0191)
        with self.assertRaises(EvaluationBudgetExceeded):
            usage.before_call("system", "message", 800)


if __name__ == "__main__":
    unittest.main()
