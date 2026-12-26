import json,tempfile,unittest,uuid
from datetime import date
import httpx
from fastapi.testclient import TestClient
from app.main import create_app
from app.store import Store
from app.service import Service
from tests.test_core import FakeTMS

class DemoTMS(FakeTMS):
    def __init__(self):
        super().__init__();self.creates={};self.auth=[]
    def handler(self,r):
        self.auth.append(r.headers.get("authorization"))
        if r.url.path=="/v1/sandbox/ndr":
            key=r.headers["idempotency-key"]
            if key not in self.creates:
                body=json.loads(r.content);self.ndr["reason_code"]=body["reason_code"]
                self.ndr["customer"]["preferred_language"]=body["language"]
                self.creates[key]={"awb":"AWB_TEST"}
            return httpx.Response(201,json=self.creates[key])
        return super().handler(r)

class PublicDemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.fake=DemoTMS()
        self.svc=Service(self.store,self.fake.client,clock=lambda:date(2026,12,25))
        self.app=create_app(self.svc,True,public_demo_enabled=True,public_demo_key="public-key",ops_tms_key="operator-key")
        self.body={"reason":"CUSTOMER_NOT_REACHABLE","language":"en","request_id":str(uuid.uuid4())}
    def tearDown(self):self.tmp.cleanup()
    def open(self,api):
        r=api.post("/api/public-demo/conversations",json=self.body)
        self.assertEqual(r.status_code,200,r.text)
        self.assertNotIn("public-key",r.text)
        self.assertEqual(r.headers["cache-control"],"no-store")
        return {"Authorization":"Bearer "+r.json()["chat_path"].split("#")[1]}
    def test_separate_key_and_confirmed_write(self):
        with TestClient(self.app) as api:
            self.assertEqual(api.get("/try").status_code,200)
            self.assertTrue(api.get("/healthz").json()["public_demo_enabled"])
            h=self.open(api);d=api.get("/api/chat",headers=h).json()
            cid=d["conversation_id"]
            self.assertEqual(self.store.get(cid)["tenant"],self.store.digest("public-key"))
            for msg in ("Tomorrow morning","yes"):
                r=api.post("/api/chat/messages",headers=h,json={"text":msg,"request_id":str(uuid.uuid4())})
                self.assertEqual(r.status_code,200)
            self.assertEqual(self.fake.events,["reattempt"])
            self.assertTrue(all(x=="Bearer public-key" for x in self.fake.auth))
            self.open(api)
            self.assertEqual(len(self.fake.creates),1)
    def test_invalid_and_disabled(self):
        with TestClient(self.app) as api:
            self.assertEqual(api.post("/api/public-demo/conversations",json={**self.body,"awb":"AWB_TEST"}).status_code,422)
            self.assertEqual(api.post("/api/public-demo/conversations",json={**self.body,"reason":"invalid"}).status_code,422)
        with TestClient(create_app(self.svc,True)) as api:
            self.assertEqual(api.get("/try").status_code,404)
            self.assertEqual(api.post("/api/public-demo/conversations",json=self.body).status_code,404)
        with self.assertRaises(ValueError):
            create_app(self.svc,True,public_demo_enabled=True,public_demo_key="same",ops_tms_key="same")
    def test_quota_and_retry_survive_restart(self):
        self.assertEqual(self.store.reserve_public_demo("a","fp",hourly=1)[0],"reserved")
        restarted=Store(self.tmp.name)
        self.assertEqual(restarted.reserve_public_demo("b","fp",hourly=1)[0],"limited")
        self.assertEqual(restarted.reserve_public_demo("a","wrong")[0],"conflict")
        self.assertEqual(restarted.reserve_public_demo("a","fp")[0],"reserved")
        self.assertEqual(restarted.reserve_public_demo("a","fp")[0],"reserved")
        self.assertEqual(restarted.reserve_public_demo("a","fp")[0],"limited")
    def test_turn_limit_and_stop(self):
        with TestClient(self.app) as api:
            h=self.open(api);cid=api.get("/api/chat",headers=h).json()["conversation_id"]
            for _ in range(25):self.store.inbound(cid,"unrelated")
            # Also enforced through the exact evaluator messages hook.
            r=api.post(f"/api/eval/conversations/{cid}/messages",json={"text":"Tomorrow morning"})
            self.assertIn("limit",r.json()["messages"][0]["text"])
            self.assertEqual(self.store.get(cid)["state"],"closed")
            self.assertEqual(self.fake.events,[])
            self.svc.turn(cid,"STOP")
            self.assertEqual(self.fake.events,["opt-out"])
    def test_quota_no_network_when_exhausted(self):
        for i in range(8):self.store.reserve_public_demo(str(i),"fp")
        with TestClient(self.app) as api:
            self.assertEqual(api.post("/api/public-demo/conversations",json=self.body).status_code,429)
            self.assertEqual(self.fake.auth,[])

if __name__=="__main__":unittest.main()
