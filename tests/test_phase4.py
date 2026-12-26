"""Customer capability and demo routes; no network or external messaging."""
import tempfile, unittest, uuid
from datetime import date
from fastapi.testclient import TestClient
from app.chat import sign
from app.main import create_app
from app.store import Store
from app.service import Service
from tests.test_core import FakeTMS
TOKEN="test-demo-token-123456789"
KEY="dedicated-test-key"
class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name);self.fake=FakeTMS()
        self.svc=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21))
        self.cid,_=self.svc.start("AWB_TEST",KEY)
        self.api=TestClient(create_app(self.svc,False,demo_enabled=True,demo_token=TOKEN,demo_tms_key=KEY));self.api.__enter__()
        self.headers={"Authorization":"Bearer "+sign(self.store,self.cid)}
    def tearDown(self):self.api.__exit__(None,None,None);self.temp.cleanup()
    def msg(self,text,request_id=None):
        return self.api.post("/api/chat/messages",headers=self.headers,json={"text":text,"request_id":request_id or str(uuid.uuid4())})
    def test_pages_and_assets(self):
        for path in ("/","/demo","/chat","/assets/styles.css","/assets/chat.js","/assets/demo.js"):
            self.assertEqual(self.api.get(path).status_code,200,path)
        self.assertIn("frame-ancestors 'none'",self.api.get("/chat").headers["content-security-policy"])
    def test_chat_requires_capability(self):
        self.assertEqual(self.api.get("/api/chat").status_code,401)
        self.assertEqual(self.api.get("/api/chat",headers={"Authorization":"Bearer modified.invalid"}).status_code,401)
        expired=sign(self.store,self.cid,ttl=-10)
        self.assertEqual(self.api.get("/api/chat",headers={"Authorization":"Bearer "+expired}).status_code,401)
    def test_chat_is_private(self):
        r=self.api.get("/api/chat",headers=self.headers);self.assertEqual(r.status_code,200)
        d=r.json();self.assertEqual(d["conversation_id"],self.cid)
        self.assertNotIn("record",d);self.assertNotIn(KEY,r.text);self.assertNotIn("customer_hash",r.text);self.assertEqual(r.headers["cache-control"],"no-store")
    def test_demo_requires_token_and_scopes_tenant(self):
        self.assertEqual(self.api.get("/api/demo/conversations").status_code,401)
        demo={"Authorization":"Bearer "+TOKEN}
        r=self.api.get("/api/demo/conversations",headers=demo)
        self.assertEqual(len(r.json()["conversations"]),1)
        link=self.api.post("/api/demo/conversations/"+self.cid+"/link",headers=demo).json()["chat_path"]
        self.assertTrue(link.startswith("/chat#"))
        other,_=self.svc.start("AWB_TEST","other-key")
        self.assertEqual(self.api.post("/api/demo/conversations/"+other+"/link",headers=demo).status_code,404)
        self.assertEqual(len(self.api.get("/api/demo/conversations",headers=demo).json()["conversations"]),1)
    def test_confirmation_retry_is_idempotent(self):
        self.assertEqual(self.msg("Tomorrow morning").status_code,200)
        rid=str(uuid.uuid4());r=self.msg("Yes, correct",rid)
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()["state"],"resolved")
        r2=self.msg("Yes, correct",rid);self.assertEqual(r2.status_code,200)
        self.assertEqual(len(self.fake.events),1)
        self.assertEqual(len(r.json()["messages"]),len(r2.json()["messages"]))
        self.assertEqual(self.msg("Different content",rid).status_code,409)
    def test_stop_and_no_further_turns(self):
        r=self.msg("STOP");self.assertEqual(r.status_code,200);self.assertEqual(r.json()["state"],"opted_out")
        self.assertEqual(self.msg("Tomorrow morning").status_code,409)
    def test_reminder_appears_on_next_poll(self):
        self.svc.process_due_reminders("2099-01-01T00:00:00+00:00")
        d=self.api.get("/api/chat",headers=self.headers).json()
        self.assertEqual(len(d["messages"]),2)
    def test_demo_disabled_by_default(self):
        with TestClient(create_app(self.svc,False)) as api:
            self.assertEqual(api.get("/demo").status_code,404)
            self.assertEqual(api.get("/api/demo/conversations").status_code,404)
    def test_unfinished_request_not_automatically_replayed(self):
        rid=str(uuid.uuid4());self.store.claim_chat_request(self.cid,rid,"Tomorrow morning")
        self.assertEqual(self.msg("Tomorrow morning",rid).status_code,409)
        self.assertEqual(len(self.store.messages(self.cid)),1)
