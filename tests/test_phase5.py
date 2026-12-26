"""Phase 5: scope, metrics, takeover, safe resume, and real customer API interaction."""
import tempfile,unittest,uuid
from datetime import date
from fastapi.testclient import TestClient
from app.chat import sign
from app.main import create_app
from app.store import Store
from app.service import Service
from tests.test_core import FakeTMS

KEY="dedicated-ops-test-key"
TOKEN="operator-token-test-123456"
class OpsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.fake=FakeTMS()
        self.svc=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21))
        self.cid,_=self.svc.start("AWB_TEST",KEY)
        self.client=TestClient(create_app(self.svc,True,ops_enabled=True,ops_token=TOKEN,ops_tms_key=KEY))
        self.client.__enter__()
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.chat={"Authorization":"Bearer "+sign(self.store,self.cid)}
    def tearDown(self):self.client.__exit__(None,None,None);self.tmp.cleanup()
    def query(self,body=None):return self.client.post("/api/ops/query",headers=self.headers,json=body or {})
    def detail(self,cid=None):return self.client.get("/api/ops/conversations/"+(cid or self.cid),headers=self.headers)
    def action(self,route,body=None,cid=None):return self.client.post("/api/ops/conversations/"+(cid or self.cid)+"/"+route,headers=self.headers,json=body or {})
    def message(self,text,id=None):return self.client.post("/api/chat/messages",headers=self.chat,json={"text":text,"request_id":id or str(uuid.uuid4())})

    def test_disabled_and_auth(self):
        with TestClient(create_app(self.svc,False)) as c:
            self.assertEqual(c.get("/ops").status_code,404)
            self.assertEqual(c.post("/api/ops/query",json={}).status_code,404)
        self.assertEqual(self.client.post("/api/ops/query",json={}).status_code,401)
        self.assertEqual(self.client.get("/api/ops/conversations/"+self.cid).status_code,401)
        self.assertEqual(self.client.get("/ops").status_code,200)
        for asset in ("ops.js","ops.css"):self.assertEqual(self.client.get("/assets/"+asset).status_code,200)
        self.assertEqual(self.query().headers["cache-control"],"no-store")

    def test_tenant_isolation(self):
        other,_=self.svc.start("AWB_TEST","another-test-tenant")
        self.assertEqual(self.query().json()["metrics"]["total"],1)
        for route in ("takeover","resume","tms","link","messages"):
            body={"text":"hi","request_id":str(uuid.uuid4())} if route=="messages" else {}
            self.assertEqual(self.action(route,body,other).status_code,404)
        self.assertEqual(self.detail(other).status_code,404)
        self.assertNotIn(KEY,self.query().text)
        self.assertNotIn(KEY,self.detail().text)
        self.assertNotIn("9999999999",self.detail().text)

    def test_filters_metrics_and_pagination(self):
        for n in range(3):
            ndr={**self.fake.ndr,"ndr_id":f"ndr-{n}","awb":f"SYNTH_AWB_{n}","brand":"Sample Brand","reason_code":"ADDRESS_ISSUE",
                 "customer":{"phone":f"900000000{n}","preferred_language":"hi"}}
            self.svc.start_from_event(KEY,ndr,{"awb":ndr["awb"],"status":"NDR"})
        count=len(self.fake.requests)
        d=self.query({"reason":"ADDRESS_ISSUE","language":"hi","search":"sample","per_page":2,"page":2}).json()
        self.assertEqual(d["total"],3);self.assertEqual(d["page"],2);self.assertEqual(len(d["rows"]),1)
        self.assertEqual(d["metrics"]["contacted"],4);self.assertEqual(d["metrics"]["resolved"],0)
        self.assertEqual(len(self.fake.requests),count)
        self.assertEqual(self.query({"state":"resolved"}).json()["total"],0)
        self.assertEqual(self.query({"owner":"human"}).json()["total"],0)
        self.assertEqual(self.query({"state":"invalid"}).status_code,422)

    def test_metrics_from_confirmed_writes_not_chat_claims(self):
        self.svc.turn(self.cid,"Tomorrow morning")
        m=self.query().json()["metrics"]
        self.assertEqual(m["resolved"],0);self.assertEqual(m["rescue_pct"],0);self.assertIsNone(m["avg_resolution_minutes"])
        self.svc.turn(self.cid,"yes")
        m=self.query().json()["metrics"]
        self.assertEqual(m["resolved"],1);self.assertEqual(m["rescue_initiated"],1);self.assertEqual(m["rescue_pct"],100)
        self.assertIsNotNone(m["avg_resolution_minutes"])
        d=self.detail().json();self.assertEqual(d["journal"][0]["state"],"applied")
        self.assertIn("TMS_WRITE_APPLIED",{e["event"] for e in d["timeline"]})

    def test_refused_resolution_not_rescue(self):
        self.svc.turn(self.cid,"I never ordered this, cancel");self.svc.turn(self.cid,"yes")
        m=self.query().json()["metrics"]
        self.assertEqual(m["resolved"],1);self.assertEqual(m["rescue_initiated"],0)

    def test_takeover_receives_chat_and_operator_reply(self):
        # A stale customer confirmation must not cause a write.
        self.svc.turn(self.cid,"Tomorrow morning")
        t=self.action("takeover").json();self.assertEqual(t["owner"],"human");self.assertEqual(t["state"],"human_review")
        self.assertTrue(t["can_reply"]);self.assertTrue(t["can_resume"])
        self.assertEqual(self.message("yes").status_code,200)
        self.assertEqual(self.fake.events,[])
        d=self.detail().json();self.assertEqual(d["messages"][-1]["sender"],"customer")
        self.assertEqual(d["messages"][-1]["text"],"yes")
        req={"text":"Can you confirm a new delivery slot?","request_id":str(uuid.uuid4())}
        self.assertEqual(self.action("messages",req).status_code,200)
        self.assertEqual(self.action("messages",req).status_code,200)
        self.assertEqual(self.action("messages",{**req,"text":"different"}).status_code,409)
        self.assertEqual(self.client.get("/api/chat",headers=self.chat).json()["messages"][-1]["sender"],"human")
        self.assertEqual(sum(e["event"]=="HUMAN_TAKEOVER" for e in self.detail().json()["timeline"]),1)
        self.assertEqual(sum(m["text"]==req["text"] for m in self.detail().json()["messages"]),1)

    def test_resume_discards_stale_proposal(self):
        self.svc.turn(self.cid,"Tomorrow morning")
        self.action("takeover")
        r=self.action("resume").json();self.assertEqual(r["owner"],"agent");self.assertIsNone(r["draft"])
        self.message("yes");self.assertEqual(self.fake.events,[])
        self.message("Tomorrow afternoon");self.message("yes")
        self.assertEqual(self.fake.events,["reattempt"])
        self.assertEqual(self.fake.ship["next_attempt"]["slot"],"afternoon")

    def test_pincode_escalation_takeover_and_stop(self):
        self.svc.turn(self.cid,"Flat 12, Sample Avenue, near Library, 506371")
        self.svc.turn(self.cid,"522918");self.svc.turn(self.cid,"522019")
        self.assertEqual(self.query({"state":"human_review"}).json()["total"],1)
        self.assertEqual(self.action("takeover").json()["owner"],"human")
        self.assertEqual(self.message("STOP").json()["state"],"opted_out")
        self.assertEqual(self.action("messages",{"text":"Hello","request_id":str(uuid.uuid4())}).status_code,409)
        self.assertEqual(self.action("resume").status_code,409)
        self.assertEqual(self.fake.events,["opt-out"])

    def test_pending_write_never_taken_over_or_replaced(self):
        self.svc.turn(self.cid,"Tomorrow morning");self.fake.lost=True;self.fake.fail=True
        self.svc.turn(self.cid,"yes")
        self.assertEqual(self.action("takeover").status_code,409)
        oid=self.store.pending(self.cid)[0];self.store.defer_operation(oid,"TEST_AMBIGUOUS")
        self.assertTrue(self.action("takeover").json()["unreconciled_write"])
        self.assertEqual(self.action("resume").status_code,409)
        self.assertEqual(self.fake.events,["reattempt"])

    def test_live_tms_read_only_on_demand(self):
        original=len(self.fake.requests);self.query();self.detail()
        self.assertEqual(len(self.fake.requests),original)
        t=self.action("tms");self.assertEqual(t.status_code,200)
        self.assertEqual(t.json()["status"],"NDR")
        self.assertEqual(len(self.fake.requests),original+1)
        self.assertNotIn("address",t.json())
        r=self.action("link").json();self.assertTrue(r["chat_path"].startswith("/chat#"))
        self.assertNotIn(KEY,r["chat_path"])

    def test_no_human_reply_without_takeover(self):
        self.assertEqual(self.action("messages",{"text":"Hello","request_id":str(uuid.uuid4())}).status_code,409)
        self.assertEqual(self.action("resume").status_code,409)

    def test_suppressed_customer_other_conversation_cannot_be_contacted(self):
        ndr={**self.fake.ndr,"ndr_id":"second","awb":"SECOND"}
        other,_=self.svc.start_from_event(KEY,ndr,{"awb":"SECOND","status":"NDR"})
        self.action("takeover",cid=other)
        self.svc.turn(self.cid,"STOP")
        d=self.detail(other).json();self.assertEqual(d["state"],"opted_out")
        self.assertFalse(d["can_reply"])
        self.assertEqual(self.action("messages",{"text":"Hello","request_id":str(uuid.uuid4())},other).status_code,409)

if __name__=="__main__":unittest.main()
