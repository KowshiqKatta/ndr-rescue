"""Offline unit/integration tests. Run: python -m unittest discover -s tests -p test_agent_workflows.py -v"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from cryptography.fernet import Fernet
from app import database, agent
from app.conversations import start_conversation
from app.llm import CustomerIntent
from app.reminders import run_reminders
from app.address import parse_address


class FakeTMS:
    def __init__(self, *_):
        self.shipment = {"status": "NDR", "payment_mode": "cod", "opted_out": False,
                         "address": {"city": "Bengaluru"}}
        self.writes = []
        self.fail_after_write = False
        self.fail_optout = False

    def _write(self, action, key):
        self.writes.append((action, key))
        if self.fail_after_write:
            raise TimeoutError("simulated lost acknowledgement")
        return self.shipment

    def get_shipment(self, awb):
        return self.shipment.copy()

    def schedule_reattempt(self, awb, date, slot, idempotency_key):
        self.shipment.update(status="REATTEMPT_SCHEDULED", next_attempt={"date":date, "slot":slot})
        return self._write("reattempt", idempotency_key)

    def update_address(self, awb, address, idempotency_key):
        self.shipment["address"] = dict(address)
        return self._write("address_update", idempotency_key)

    def check_pincode(self, pincode):
        return {"serviceable": pincode == "560038", "city": "Bengaluru"}

    def switch_to_prepaid(self, awb, idempotency_key):
        self.shipment["payment_mode"] = "prepaid"
        return self._write("prepaid", idempotency_key)

    def mark_rto(self, awb, reason, idempotency_key):
        self.shipment["status"] = "RTO_CONFIRMED"
        return self._write("rto", idempotency_key)

    def opt_out(self, awb, idempotency_key):
        if self.fail_optout:
            raise TimeoutError("offline")
        self.shipment["opted_out"] = True
        return self._write("opt_out", idempotency_key)

    def close(self):
        pass


class Workflows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from pathlib import Path
        self.enterContext(patch.object(database, "DB_PATH", Path(self.tmp.name) / "test.db"))
        self.enterContext(patch.dict(os.environ, {"TMS_CREDENTIAL_SECRET": Fernet.generate_key().decode(),
                                                  "TMS_BASE_URL": "https://mock.invalid",
                                                  "REMINDER_AFTER_MINUTES": "1", "HANDOFF_AFTER_MINUTES": "1"}))
        database.init_database()
        self.tms = FakeTMS()
        self.enterContext(patch.object(agent, "make_tms", return_value=self.tms))
        self.cid = self.new()

    def new(self, ndr="N1", awb="A1", tenant="fake-tenant", lang="en"):
        event = {"ndr_id": ndr, "awb": awb, "reason_code": "CUSTOMER_NOT_REACHABLE",
                 "customer": {"preferred_language": lang}}
        return start_conversation(event, tenant)["conversation_id"]

    def send(self, text, intent=None, offset=None, slot=None, lang="en"):
        # The model is mocked; these tests verify downstream state and writes.
        with patch.object(agent, "analyze_message", return_value=CustomerIntent(
                intent=intent or "unknown", language=lang, day_offset=offset, slot=slot)):
            return agent.process_message(self.cid, text)

    def state(self):
        with database.get_db() as conn:
            return dict(conn.execute("SELECT * FROM conversations WHERE id=?", (self.cid,)).fetchone())

    def action(self):
        with database.get_db() as conn:
            return dict(conn.execute("SELECT * FROM actions WHERE conversation_id=?", (self.cid,)).fetchone())

    def valid_offset(self):
        return next(i for i in range(4) if agent.valid_date(datetime.now(agent.IST).date()+timedelta(days=i)))

    def test_reschedule_confirmation_and_duplicate(self):
        self.send("deliver tomorrow evening", "reschedule", self.valid_offset(), "evening")
        self.assertEqual(self.state()["state"], "AWAITING_CONFIRMATION")
        self.assertEqual(self.tms.writes, [])
        self.send("Yes, correct")
        self.send("Yes, correct")
        self.assertEqual(len(self.tms.writes), 1)
        self.assertEqual(self.action()["status"], "SUCCESS")

    def test_lost_ack_verified_by_get(self):
        self.tms.fail_after_write = True
        self.send("deliver tomorrow evening", "reschedule", self.valid_offset(), "evening")
        self.send("yes")
        self.assertEqual(self.state()["state"], "RESOLVED")
        self.assertEqual(len(self.tms.writes), 1)

    def test_sunday_rejected(self):
        sunday = (6 - datetime.now(agent.IST).weekday()) % 7
        if sunday > 3:
            sunday = 5
        self.send("Sunday", "reschedule", sunday, "morning")
        self.assertEqual(self.state()["state"], "COLLECTING_DETAILS")
        self.assertFalse(self.tms.writes)

    def test_prepaid_confirmation(self):
        self.send("Can I pay online?", "prepaid")
        self.assertFalse(self.tms.writes)
        self.send("Yes")
        self.assertEqual(self.tms.shipment["payment_mode"], "prepaid")
        self.assertEqual(self.action()["status"], "SUCCESS")

    def test_rto_confirmation(self):
        self.send("I never ordered this. Cancel it.", "rto")
        self.assertFalse(self.tms.writes)
        self.send("Yes, correct")
        self.assertEqual(self.tms.shipment["status"], "RTO_CONFIRMED")

    def test_address_correction_and_redaction(self):
        self.send("The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 56003")
        self.assertIn("PIN", self.send("560037")["messages"][0]["text"])
        self.assertFalse(self.tms.writes)
        self.send("Sorry, 560038")
        self.assertEqual(self.state()["state"], "AWAITING_CONFIRMATION")
        with database.get_db() as conn:
            transcript = " ".join(r["content"] for r in conn.execute("SELECT content FROM messages"))
        self.assertNotIn("Shanti Apartments", transcript)
        self.send("Yes, correct")
        self.assertEqual(self.tms.shipment["address"]["pincode"], "560038")
        self.assertEqual(self.tms.shipment["address"]["line1"], "Flat 302, Shanti Apartments, Sector 21")
        self.assertEqual(self.action()["status"], "SUCCESS")

    def test_stop_before_confirmation_and_sibling(self):
        self.send("Can I pay online?", "prepaid")
        sibling = self.new(ndr="N2")
        other = self.new(ndr="N2", tenant="other-tenant")
        self.send("STOP")
        self.assertEqual(self.tms.writes[0][0], "opt_out")
        self.assertEqual(self.state()["state"], "OPTED_OUT")
        self.assertEqual(self.send("yes"), {"messages": []})
        self.assertEqual(agent.process_message(sibling, "hi"), {"messages": []})
        self.assertNotEqual(sibling, other)
        with database.get_db() as conn:
            c = dict(conn.execute("SELECT * FROM conversations WHERE id=?", (other,)).fetchone())
            self.assertFalse(agent.is_suppressed(conn, c))

    def test_stop_after_resolution(self):
        self.send("Cancel the shipment", "rto")
        self.send("yes")
        self.send("STOP")
        self.assertEqual([w[0] for w in self.tms.writes], ["rto", "opt_out"])
        self.assertEqual(self.send("STOP"), {"messages": []})

    def test_stop_tms_failure_still_suppresses(self):
        self.tms.fail_optout = True
        self.send("STOP")
        self.assertEqual(self.action()["status"], "UNKNOWN")
        self.assertEqual(self.send("STOP"), {"messages": []})

    def test_abuse_discount_offtopic(self):
        self.send("Give me a discount")
        self.send("What is the cricket score?", "off_topic")
        self.send("You people are useless idiots, stop wasting my time")
        self.assertFalse(self.tms.writes)
        self.assertEqual(self.state()["state"], "CLOSED")

    def test_reminder_once_then_handoff(self):
        def age():
            with database.get_db() as conn:
                conn.execute("UPDATE conversations SET updated_at=datetime('now','-5 minutes')")
        age()
        run_reminders()
        run_reminders()
        age()
        run_reminders()
        with database.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM timeline_events WHERE event_type='REMINDER_SENT'").fetchone()[0], 1)
        self.assertEqual(self.state()["state"], "HUMAN_TAKEOVER")

    def test_unverified_write_handoffs(self):
        self.send("Can I pay online?", "prepaid")
        with patch.object(self.tms, "switch_to_prepaid", side_effect=TimeoutError):
            self.send("yes")
        self.assertEqual(self.state()["state"], "HUMAN_TAKEOVER")
        self.assertEqual(self.action()["status"], "UNKNOWN")

    def test_final_transport_failure_preserves_exception(self):
        import httpx
        from app.tms.client import TMSClient
        from unittest.mock import Mock
        c = TMSClient.__new__(TMSClient)
        c.client = Mock()
        c.rate_limiter = Mock()
        c.client.request.side_effect = httpx.ReadTimeout("lost")
        with patch("app.tms.client.time.sleep"):
            with self.assertRaises(httpx.ReadTimeout):
                c._request_with_retries("POST", "/test", idempotency_key="stable-key")
        self.assertEqual(c.client.request.call_count, 4)
        self.assertTrue(all(call.kwargs["headers"]["Idempotency-Key"] == "stable-key" for call in c.client.request.call_args_list))

    def test_native_address_parser(self):
        p = parse_address("முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020")
        self.assertEqual(p, {"line1":"B-17, Green Park Extension","landmark":"Hanuman temple","pincode":"600020"})

    def test_multi_turn_date_and_slot(self):
        self.send("tomorrow", "reschedule", self.valid_offset(), None)
        self.send("evening", "reschedule", None, "evening")
        self.assertEqual(self.state()["state"], "AWAITING_CONFIRMATION")
        self.send("yes")
        self.assertEqual(self.action()["status"], "SUCCESS")


if __name__ == "__main__":
    unittest.main()
