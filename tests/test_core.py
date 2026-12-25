import tempfile, unittest, json
from datetime import date
from collections import Counter
import httpx
from fastapi.testclient import TestClient
from app.tms import TmsClient, RateLimiter, TmsError
from app.store import Store
from app.service import Service
from app.main import create_app

class FakeTMS:
    def __init__(self):
        self.events=[];self.keys={};self.requests=[];self.lost=False;self.fail=False
        self.ndr={"ndr_id":"ndr-test","awb":"AWB_TEST","brand":"Demo","reason_code":"CUSTOMER_NOT_REACHABLE","customer":{"phone":"9999999999","preferred_language":"en"},"address":{"city":"Mumbai","line1":"private","pincode":"400001"}}
        self.ship={"awb":"AWB_TEST","status":"NDR","address":self.ndr["address"],"payment_mode":"COD","opted_out":False,"next_attempt":None}
    def handler(self,r):
        p=r.url.path; self.requests.append((r.method,p,r.headers.get("idempotency-key")))
        if p=="/v1/ndr":
            return httpx.Response(200,json={"data":[self.ndr],"page":1,"per_page":50,"total":1,"next_page":None})
        if p.startswith("/v1/pincodes/"):
            pin=p.split("/")[-1];return httpx.Response(200,json={"pincode":pin,"valid":len(pin)==6,"serviceable":pin=="560038"})
        if r.method=="GET":return httpx.Response(200,json=self.ship)
        key=r.headers["idempotency-key"]; action=p.split("/")[-1];body=json.loads(r.content)
        if key not in self.keys:
            self.events.append(action)
            if action=="reattempt":self.ship.update(status="REATTEMPT_SCHEDULED",next_attempt={"date":body["date"],"slot":body["slot"]})
            elif action=="address":self.ship["address"]=body
            elif action=="payment-mode":self.ship.update(payment_mode="PREPAID_PENDING",payment_link="https://example.invalid/pay")
            elif action=="rto":self.ship["status"]="RTO_CONFIRMED"
            elif action=="opt-out":self.ship["opted_out"]=True
            self.keys[key]=dict(self.ship)
            if self.lost:raise httpx.ReadError("response lost")
        if self.fail:raise httpx.ReadError("unavailable")
        return httpx.Response(200,json=self.keys[key])
    def client(self,key,attempts=2):
        return TmsClient(key,client=httpx.Client(base_url="https://example.invalid",transport=httpx.MockTransport(self.handler)),limiter=RateLimiter(limit=10000),sleep=lambda _:None,attempts=attempts)

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.fake=FakeTMS()
        self.s=Service(self.store,self.fake.client,clock=lambda:date(2026,12,25))
    def tearDown(self):self.tmp.cleanup()
    def start(self):return self.s.start("AWB_TEST","secret-test-key")[0]
    def test_http_contract_and_duplicate_confirm(self):
        with TestClient(create_app(self.s,True)) as api:
            r=api.post("/api/eval/conversations",json={"awb":"AWB_TEST","tms_api_key":"test"})
            self.assertEqual(r.status_code,200); cid=r.json()["conversation_id"]
            path=f"/api/eval/conversations/{cid}/messages"
            self.assertIn("confirm",api.post(path,json={"text":"Tomorrow morning"}).json()["messages"][0]["text"].lower())
            self.assertEqual(self.fake.events,[])
            self.assertIn("scheduled",api.post(path,json={"text":"Yes, correct"}).json()["messages"][0]["text"])
            self.assertEqual(api.post(path,json={"text":"yes"}).json(),{"messages":[]})
            self.assertEqual(self.fake.events,["reattempt"])
    def test_lost_response_same_key(self):
        cid=self.start();self.s.turn(cid,"Tomorrow morning");self.fake.lost=True
        self.assertIn("scheduled",self.s.turn(cid,"yes")[0])
        posts=[x[2] for x in self.fake.requests if x[0]=="POST"]
        self.assertEqual(len(posts),2);self.assertEqual(posts[0],posts[1]);self.assertEqual(self.fake.events,["reattempt"])
    def test_restart_recovery(self):
        cid=self.start();self.s.turn(cid,"Tomorrow morning");self.fake.lost=True;self.fake.fail=True
        self.assertIn("not confirmed",self.s.turn(cid,"yes")[0]); self.assertEqual(len(self.store.pending()),1)
        self.fake.fail=False
        s2=Service(Store(self.tmp.name),self.fake.client,clock=lambda:date(2026,12,25))
        s2.recover();self.assertEqual(self.store.get(cid)["state"],"resolved");self.assertEqual(self.fake.events,["reattempt"])
        self.assertEqual(len({x[2] for x in self.fake.requests if x[0]=="POST"}),1)
    def test_sunday_reject(self):
        cid=self.start();self.s.turn(cid,"day after tomorrow morning");self.s.turn(cid,"yes")
        self.assertEqual(self.fake.events,[])
    def test_prepaid(self):
        cid=self.start();self.s.turn(cid,"Can I pay online?");self.s.turn(cid,"yes")
        self.assertEqual(self.fake.events,["payment-mode"])
    def test_rto(self):
        cid=self.start();self.s.turn(cid,"I never ordered this. Cancel it.");self.s.turn(cid,"yes")
        self.assertEqual(self.fake.events,["rto"])
    def test_stop(self):
        cid=self.start();self.assertIn("opted out",self.s.turn(cid,"STOP")[0]);self.assertEqual(self.s.turn(cid,"tomorrow morning"),[])
        self.assertEqual(self.fake.events,["opt-out"])
    def test_optout_pending_no_repeat(self):
        cid=self.start();self.fake.lost=True;self.fake.fail=True
        self.assertEqual(len(self.s.turn(cid,"STOP")),1);self.fake.fail=False;self.s.recover()
        self.assertEqual(sum("opted out" in m["text"] for m in self.store.messages(cid)),1)
    def test_address(self):
        cid=self.start();self.s.turn(cid,"The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038");self.s.turn(cid,"yes")
        self.assertEqual(self.fake.events,["address"]);self.assertEqual(self.fake.ship["address"]["landmark"],"SBI ATM")
    def test_unserviceable_pin(self):
        cid=self.start();self.s.turn(cid,"Flat 302, Shanti Apartments, near SBI ATM, pincode 000000");self.s.turn(cid,"yes")
        self.assertEqual(self.fake.events,[])
    def test_hindi_tamil_and_hinglish(self):
        for t in ("कल सुबह","நாளை காலை","kal subah"):
            # Independent stores for each case
            with tempfile.TemporaryDirectory() as d:
                fake=FakeTMS();s=Service(Store(d),fake.client,clock=lambda:date(2026,12,25))
                cid=s.start("AWB_TEST","key")[0];s.turn(cid,t);s.turn(cid,"yes")
                self.assertEqual(fake.events,["reattempt"],t)
    def test_eval_disabled(self):
        with TestClient(create_app(self.s,False)) as api:
            self.assertEqual(api.post("/api/eval/conversations",json={}).status_code,404)
    def test_encrypted_key_and_phone_not_plaintext(self):
        self.start()
        b=self.store.db.read_bytes()
        self.assertNotIn(b"secret-test-key",b);self.assertNotIn(b"9999999999",b)
    def test_repeated_start(self):
        cid=self.start(); self.assertEqual(self.start(),cid)
        self.assertEqual(len(self.store.messages(cid)),1)

class ClientTests(unittest.TestCase):
    def test_pagination(self):
        seen=[]
        def handler(r):
            p=int(r.url.params["page"]);seen.append(p)
            return httpx.Response(200,json={"data":[{"id":p}],"next_page":p+1 if p<3 else None})
        c=TmsClient("k",client=httpx.Client(base_url="https://example.invalid",transport=httpx.MockTransport(handler)),limiter=RateLimiter(100),sleep=lambda _:None)
        self.assertEqual(list(c.iter_ndr()),[{"id":1},{"id":2},{"id":3}]);self.assertEqual(seen,[1,2,3])
    def test_limiter(self):
        clock=[0.];sleep=lambda s:clock.__setitem__(0,clock[0]+s)
        cap=RateLimiter(2,60,clock=lambda:clock[0],sleep=sleep)
        cap.acquire("k");cap.acquire("k");cap.acquire("k");self.assertEqual(clock[0],60)
    def test_429_retry_after(self):
        clock=[0.];sleep=lambda s:clock.__setitem__(0,clock[0]+s);calls=[]
        def handler(r):
            calls.append(clock[0])
            return httpx.Response(429,headers={"Retry-After":"24"},json={"error":{"code":"RATE_LIMITED"}}) if len(calls)==1 else httpx.Response(200,json={"data":[]})
        c=TmsClient("k",client=httpx.Client(base_url="https://example.invalid",transport=httpx.MockTransport(handler)),limiter=RateLimiter(clock=lambda:clock[0],sleep=sleep),sleep=sleep)
        c.list_ndr();self.assertGreaterEqual(calls[1]-calls[0],24)
if __name__=="__main__":unittest.main()
