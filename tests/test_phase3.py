from __future__ import annotations
import unittest,tempfile
from datetime import datetime,timezone,timedelta,date
from copy import deepcopy
from app.store import Store
from app.service import Service
from app.worker import Worker,WorkerConfig
from app.tms import TmsError
from app.main import create_app
from fastapi.testclient import TestClient
from tests.test_core import FakeTMS

NOW=datetime(2026,12,21,tzinfo=timezone.utc)
def event(i,age=5,phone=None):
    return {"ndr_id":f"NDR-{i}","awb":f"AWB-{i}","reason_code":"CUSTOMER_NOT_REACHABLE","brand":"Synthetic","attempted_at":(NOW-timedelta(minutes=age)).isoformat(),
            "customer":{"phone":phone or f"90000000{i:02}","preferred_language":"en"},"address":{"city":"Mumbai","line1":"Private","pincode":"400001"}}
class Feed:
    def __init__(self,pages):
        self.pages=pages;self.calls=[];self.closed=set();self.opted=set();self.fail=False
    def client(self,key):return self
    def close(self):pass
    def list_ndr(self,*,status=None,page=1,per_page=50,awb=None):
        self.calls.append(page)
        if self.fail: raise TmsError(500,"INTERNAL")
        data=self.pages[page-1]
        return {"data":data,"next_page":page+1 if page<len(self.pages) else None}
    def get_shipment(self,awb):
        return {"awb":awb,"status":"RTO_CONFIRMED" if awb in self.closed else "NDR","opted_out":awb in self.opted}
class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();self.store=Store(self.dir.name);self.feed=Feed([[event(1),event(2,age=180)],[event(3)]])
        self.service=Service(self.store,self.feed.client,clock=lambda:NOW.date())
        self.worker=Worker(self.service,WorkerConfig("test-key",import_batch=1),clock=lambda:NOW)
    def tearDown(self):self.dir.cleanup()
    def test_pagination_restart_dedupe_and_stale(self):
        result=self.worker.run_once();self.assertEqual(result["poll"]["queued"],1);self.assertEqual(result["import"]["imported"],1)
        w2=Worker(Service(Store(self.dir.name),self.feed.client,clock=lambda:NOW.date()),self.worker.config,clock=lambda:NOW)
        self.assertEqual(w2.run_once()["poll"]["page"],2)
        self.assertEqual(w2.run_once()["poll"]["page"],1)
        self.assertEqual(w2.store.worker_counts(w2.tenant)["conversations"],{"awaiting_reply":2})
        self.assertEqual(self.feed.calls,[1,2,1])
    def test_failure_does_not_advance_cursor(self):
        self.feed.fail=True;res=self.worker.run_once()
        self.assertEqual(self.store.cursor(self.worker.tenant),1);self.assertTrue(res["errors"])
        self.feed.fail=False;self.assertEqual(self.worker.run_once()["poll"]["page"],1)
    def test_closed_shipments_skipped(self):
        self.feed.closed.add("AWB-1");res=self.worker.run_once()
        self.assertEqual(res["import"]["skipped"],1);self.assertEqual(self.store.worker_counts(self.worker.tenant)["conversations"],{})
    def test_optout_suppresses_greeting(self):
        self.feed.opted.add("AWB-1");self.worker.run_once()
        cid=self.store.conversation_for_ndr(self.worker.tenant,"NDR-1")
        self.assertEqual(self.store.get(cid)["state"],"opted_out");self.assertEqual(self.store.messages(cid),[])
    def test_inbox_is_encrypted(self):
        self.worker.poll_page()
        self.assertNotIn(b"9000000001",self.store.db.read_bytes())
        self.assertEqual(len(self.store.inbox_due(self.worker.tenant,3)),1)
    def test_health_disabled(self):
        with TestClient(create_app(self.service,True)) as client:
            self.assertFalse(client.get("/healthz").json()["background"]["enabled"])
    def test_worker_lifecycle(self):
        self.worker.start();self.assertTrue(self.worker.health()["running"])
        self.assertTrue(self.worker.stop(timeout=5))
    def test_reminders_tenant_scoped(self):
        self.worker.run_once()
        other=event(999);other_id,_=self.store.start("other-key",other,{"awb":other["awb"],"status":"NDR"},"en","Hello")
        stats=self.service.process_due_reminders("2099-01-01T00:00:00+00:00",tenant=self.worker.tenant)
        self.assertEqual(stats["reminded"],1);self.assertEqual(len(self.store.messages(other_id)),1)
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();self.store=Store(self.dir.name);self.fake=FakeTMS()
        self.s=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21));self.cid=self.s.start("AWB_TEST","test-key")[0]
    def tearDown(self):self.dir.cleanup()
    def make_unknown(self):
        self.s.turn(self.cid,"Tomorrow morning");self.fake.lost=True;self.fake.fail=True
        self.s.turn(self.cid,"yes");return self.store.pending()[0]
    def test_backoff_and_original_key(self):
        oid=self.make_unknown();self.assertEqual(self.store.pending(due_only=True),[])
        self.fake.fail=False
        self.s.recover()
        self.assertEqual(self.store.operation(oid)["state"],"applied")
        self.assertEqual(len({x[2] for x in self.fake.requests if x[0]=="POST"}),1)
    def test_exhaustion_is_bounded(self):
        oid=self.make_unknown()
        for _ in range(8):self.s.recover()
        self.assertEqual(self.store.operation(oid)["state"],"needs_review")
        self.assertEqual(self.store.operation(oid)["attempts"],5);self.assertEqual(self.store.pending(),[])
    def test_reconcile_matching_timeline_without_replay(self):
        oid=self.make_unknown();op=self.store.operation(oid)
        self.fake.ship["timeline"]=[{"event":"REATTEMPT_SCHEDULED","at":(datetime.fromisoformat(op["created_at"])+timedelta(seconds=1)).isoformat()}]
        self.fake.fail=False;posts=len([r for r in self.fake.requests if r[0]=="POST"])
        self.s.recover()
        self.assertEqual(self.store.operation(oid)["state"],"applied");self.assertEqual(len([r for r in self.fake.requests if r[0]=="POST"]),posts)
    def test_stale_unknown_needs_review(self):
        oid=self.make_unknown();self.s.clock=lambda:date(2026,12,24)
        self.s.recover()
        self.assertEqual(self.store.operation(oid)["error_code"],"STALE_REATTEMPT")
        self.assertEqual(self.store.operation(oid)["state"],"needs_review")
