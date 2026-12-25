"""Offline tests for operations, chat, polling and the observed prepaid TMS state."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import database, agent, poller
from app.action_executor import verified_outcome
from app.conversations import start_conversation
from app.main import app


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(database,"DB_PATH",Path(self.tmp.name)/"test.db"))
        self.enterContext(patch.dict(os.environ, {
            "TMS_API_KEY":"demo-key", "TMS_BASE_URL":"https://mock.invalid",
            "TMS_CREDENTIAL_SECRET":Fernet.generate_key().decode(),
            "OPS_USERNAME":"ops","OPS_PASSWORD":"testing-only",
            "ENABLE_POLLING":"false","ENABLE_EVAL":"true"
        }))
        database.init_database()
        self.client = TestClient(app)
        self.auth = ("ops","testing-only")
        self.cid = self.new("demo-key","N1","A1")
        self.other_id = self.new("evaluator-key","N1","A1")

    def new(self, key, ndr, awb, opted_out=False):
        return start_conversation({"ndr_id":ndr,"awb":awb,"reason_code":"CUSTOMER_NOT_REACHABLE",
                                   "customer":{"preferred_language":"en"}}, key, opted_out=opted_out)["conversation_id"]

    def test_protected_console(self):
        self.assertEqual(self.client.get("/ops").status_code,401)
        self.assertEqual(self.client.get("/api/ops/summary").status_code,401)
        self.assertEqual(self.client.get("/ops",auth=self.auth).status_code,200)
        self.assertIn("Delivery rescue desk",self.client.get("/ops",auth=self.auth).text)

    def test_ops_scope_and_filter(self):
        data=self.client.get("/api/ops/conversations",auth=self.auth).json()
        self.assertEqual(data["total"],1)
        self.assertEqual(data["items"][0]["id"],self.cid)
        self.assertEqual(self.client.get("/api/ops/conversations?state=RESOLVED",auth=self.auth).json()["total"],0)
        self.assertEqual(self.client.get(f"/api/ops/conversations/{self.other_id}",auth=self.auth).status_code,404)
        detail=self.client.get(f"/api/ops/conversations/{self.cid}",auth=self.auth).json()
        self.assertNotIn("tenant_scope", detail)
        self.assertNotIn("pending_action", detail)
        self.assertIn("messages",detail)

    def test_shipment_timeline_across_ndrs(self):
        sibling = self.new("demo-key", "N2", "A1")
        self.new("demo-key", "N3", "A2")
        self.new("evaluator-key", "N4", "A1")

        response = self.client.post(
            f"/api/ops/conversations/{sibling}/takeover",
            auth=self.auth
        )
        self.assertEqual(response.status_code, 200)

        expected = [
            ("N1", "CONVERSATION_STARTED"),
            ("N2", "CONVERSATION_STARTED"),
            ("N2", "OPERATOR_TAKEOVER"),
        ]

        for cid in (self.cid, sibling):
            response = self.client.get(
                f"/api/ops/conversations/{cid}",
                auth=self.auth
            )
            self.assertEqual(response.status_code, 200)
            timeline = response.json()["timeline"]
            self.assertEqual(
                [(e["ndr_id"], e["event_type"]) for e in timeline],
                expected
            )

    def test_public_chat_scope(self):
        self.assertEqual(self.client.get(f"/chat/{self.cid}").status_code,200)
        self.assertEqual(self.client.get(f"/api/chat/{self.other_id}").status_code,404)
        d=self.client.get(f"/api/chat/{self.cid}").json()
        self.assertEqual(d["messages"][0]["role"],"agent")
        self.assertNotIn("tenant_scope",d)

    def test_takeover_and_reply(self):
        self.assertEqual(self.client.post(f"/api/ops/conversations/{self.cid}/reply",auth=self.auth,json={"template":"review"}).status_code,409)
        self.assertEqual(self.client.post(f"/api/ops/conversations/{self.cid}/takeover",auth=self.auth).status_code,200)
        r=self.client.post(f"/api/chat/{self.cid}/messages",json={"text":"Hello"})
        self.assertEqual(r.json(),{"messages":[]})
        reply=self.client.post(f"/api/ops/conversations/{self.cid}/reply",auth=self.auth,json={"template":"review"})
        self.assertEqual(reply.status_code,200)
        h=self.client.get(f"/api/chat/{self.cid}").json()
        self.assertEqual(h["state"],"HUMAN_TAKEOVER")
        self.assertEqual(h["messages"][-1]["role"],"operator")
        self.assertEqual(self.client.get("/api/ops/summary",auth=self.auth).json()["takeover"],1)

    def test_optout_suppresses_human_and_chat(self):
        stopped=self.new("demo-key","N2","A2",True)
        self.assertEqual(self.client.post(f"/api/chat/{stopped}/messages",json={"text":"Hello"}).json(),{"messages":[]})
        self.assertEqual(self.client.post(f"/api/ops/conversations/{stopped}/takeover",auth=self.auth).status_code,409)
        self.assertEqual(self.client.post(f"/api/ops/conversations/{stopped}/reply",auth=self.auth,json={"template":"review"}).status_code,409)

    def test_cross_origin_blocked(self):
        r=self.client.post("/api/ops/sync",auth=self.auth,headers={"Origin":"https://other.example"})
        self.assertEqual(r.status_code,403)

    def test_metrics_no_uncontacted_optouts(self):
        self.new("demo-key","N2","A2",True)
        d=self.client.get("/api/ops/summary",auth=self.auth).json()
        self.assertEqual(d["total"],2)
        self.assertEqual(d["contacted"],1)
        self.assertEqual(d["resolved"],0)
        self.assertEqual(d["opted_out"],1)

    def test_prepaid_pending_requires_payment_link_event(self):
        self.assertTrue(verified_outcome("prepaid",{},{"payment_mode":"PREPAID_PENDING",
                                                       "timeline":[{"event":"PAYMENT_LINK_SENT"}]}))
        self.assertFalse(verified_outcome("prepaid",{},{"payment_mode":"PREPAID_PENDING","timeline":[]}))
        self.assertFalse(verified_outcome("prepaid",{},{"payment_mode":"COD","timeline":[]}))

    def test_poll_cursor_and_dedup(self):
        event={"ndr_id":"N2","awb":"A2","reason_code":"CUSTOMER_NOT_REACHABLE","customer":{"preferred_language":"en"}}
        class Fake:
            seen=[]
            def __init__(self,*args): pass
            def get_ndr_page(self,page,per_page):
                self.seen.append(page)
                return {"data":[event],"next_page":2 if page==1 else None}
            def get_shipment(self,awb): return {"opted_out":False}
            def close(self): pass
        with patch.object(poller,"TMSClient",Fake):
            first=poller.sync_next_page()
            second=poller.sync_next_page()
            self.assertEqual(first["started"],1)
            self.assertEqual(first["next_page"],2)
            self.assertEqual(second["skipped"],1)
            self.assertEqual(second["next_page"],1)
            self.assertEqual(Fake.seen,[1,2])
        self.assertEqual(self.client.get("/api/ops/conversations",auth=self.auth).json()["total"],2)

    def test_poll_remote_optout(self):
        event={"ndr_id":"N3","awb":"A3","reason_code":"CUSTOMER_NOT_REACHABLE","customer":{"preferred_language":"en"}}
        class Fake:
            def __init__(self,*args): pass
            def get_ndr_page(self,page,per_page): return {"data":[event],"next_page":None}
            def get_shipment(self,awb): return {"opted_out":True}
            def close(self): pass
        with patch.object(poller,"TMSClient",Fake):
            result=poller.sync_next_page()
        self.assertEqual(result["started"],0)
        self.assertEqual(result["skipped"],1)
        items=self.client.get("/api/ops/conversations?state=OPTED_OUT",auth=self.auth).json()["items"]
        self.assertEqual(len(items),1)
        h=self.client.get("/api/chat/"+items[0]["id"]).json()
        self.assertEqual(h["messages"],[])


if __name__=="__main__":
    unittest.main()
