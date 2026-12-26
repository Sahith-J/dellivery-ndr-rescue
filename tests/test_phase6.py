"""Deployment evaluator UX, constrained brand configuration, maintenance-only worker."""
import json,tempfile,unittest,uuid
from pathlib import Path
from datetime import date
from fastapi.testclient import TestClient
from app.main import create_app
from app.policy import BrandPolicy,BrandPolicies
from app.service import Service
from app.store import Store
from app.worker import Worker,WorkerConfig
from tests.test_core import FakeTMS

class Phase6(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.fake=FakeTMS()
        self.svc=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21))
    def tearDown(self):self.tmp.cleanup()
    def configured(self,**kwargs):
        self.svc.brand_policies=BrandPolicies({"demo":BrandPolicy(**kwargs)})
    def test_brand_loader_and_validation(self):
        file=Path(self.tmp.name)/"policies.json"
        file.write_text(json.dumps({"brands":{"Demo":{"tone":"warm","allowed_actions":["address"],"languages":["hi","en"]}}}))
        policies=BrandPolicies.load(file);self.assertEqual(policies.for_brand("  DEMO ").tone,"warm")
        self.assertEqual(policies.for_brand("unknown"),BrandPolicy())
        file.write_text(json.dumps({"brands":{"Demo":{"allowed_actions":["refund"]}}}))
        with self.assertRaises(ValueError):BrandPolicies.load(file)
    def test_brand_greeting_actions_confirmation(self):
        self.configured(tone="warm",allowed_actions=("address",))
        cid,msgs=self.svc.start("AWB_TEST","key")
        self.assertIn("Happy to help",msgs[0]);self.assertIn("correct address",msgs[0]);self.assertNotIn("reschedule",msgs[0])
        ans=self.svc.turn(cid,"Flat 1, Sample Road, near Library, pincode 560038")
        self.assertIn("Happy to help",ans[0]);self.assertIn("Please confirm",ans[0]);self.assertEqual(self.fake.events,[])
        self.svc.turn(cid,"yes")
        self.assertEqual(self.fake.events,["address"])
    def test_brand_blocks_tms_actions(self):
        self.configured(allowed_actions=("reattempt",))
        cid,_=self.svc.start("AWB_TEST","key")
        self.assertIn("not available",self.svc.turn(cid,"Can I pay online?")[0])
        self.assertEqual(self.store.get(cid)["state"],"human_review")
        self.assertEqual(self.fake.events,[])
        self.assertIn("BRAND_POLICY_BLOCKED",{e["event"] for e in self.store.timeline(cid)})
    def test_confirmation_rechecks_policy_after_restart(self):
        cid,_=self.svc.start("AWB_TEST","key")
        self.svc.turn(cid,"Can I pay online?")
        self.configured(allowed_actions=("reattempt",))
        self.assertIn("not available",self.svc.turn(cid,"yes")[0])
        self.assertEqual(self.fake.events,[])
    def test_brand_languages_and_stop_independent(self):
        self.fake.ndr["customer"]["preferred_language"]="ta"
        self.configured(languages=("en","hi"),allowed_actions=("reattempt",))
        cid,msgs=self.svc.start("AWB_TEST","key")
        self.assertEqual(self.store.get(cid)["lang"],"en")
        self.assertIn("supported languages",self.svc.turn(cid,"நாளை காலை")[0])
        self.assertEqual(self.fake.events,[])
        self.svc.turn(cid,"செய்திகளை நிறுத்துங்கள்")
        self.assertEqual(self.fake.events,["opt-out"])
    def test_playground_opens_scoped_customer_link(self):
        with TestClient(create_app(self.svc,True)) as api:
            self.assertEqual(api.get("/").status_code,200)
            self.assertEqual(api.get("/eval-playground").status_code,200)
            r=api.post("/api/eval/playground",json={"awb":"AWB_TEST","tms_api_key":"eval-tenant-key","request_id":str(uuid.uuid4())})
            self.assertEqual(r.status_code,200)
            self.assertNotIn("eval-tenant-key",r.text)
            h={"Authorization":"Bearer "+r.json()["chat_path"].split("#")[1]}
            self.assertEqual(api.get("/api/chat",headers=h).status_code,200)
            self.assertEqual(r.headers["cache-control"],"no-store")
            # Exact evaluator contract still unchanged.
            exact=api.post("/api/eval/conversations",json={"awb":"AWB_TEST","tms_api_key":"eval-tenant-key"}).json()
            self.assertEqual(set(exact),{"conversation_id","messages"})
    def test_playground_disabled(self):
        with TestClient(create_app(self.svc,False)) as api:
            self.assertEqual(api.get("/eval-playground").status_code,404)
            self.assertEqual(api.post("/api/eval/playground",json={}).status_code,404)
    def test_maintenance_mode_does_not_poll_TMS(self):
        worker=Worker(self.svc,WorkerConfig("key",poll_enabled=False))
        self.assertEqual(len(self.fake.requests),0)
        result=worker.run_once()
        self.assertEqual(set(result),{"reminders","recovery","errors"})
        self.assertEqual(len(self.fake.requests),0)
        self.assertFalse(worker.health()["poll_enabled"])
    def test_brand_policy_reflected_in_chat_snapshot(self):
        self.configured(allowed_actions=("address",))
        with TestClient(create_app(self.svc,True)) as api:
            r=api.post("/api/eval/playground",json={"awb":"AWB_TEST","tms_api_key":"eval-key","request_id":str(uuid.uuid4())})
            d=api.get("/api/chat",headers={"Authorization":"Bearer "+r.json()["chat_path"].split("#")[1]}).json()
            self.assertEqual(d["allowed_actions"],["address"])

if __name__=="__main__":unittest.main()
