"""Bounded pincode validation, with the reported sandbox rejection examples."""
import json
import tempfile
import unittest
import uuid
import httpx
from fastapi.testclient import TestClient
from app.agent import tr
from app.chat import sign
from app.main import create_app
from app.service import Service
from app.store import Store
from tests.test_core import FakeTMS


class PincodeRetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.fake=FakeTMS()
        self.fake.ndr["reason_code"]="ADDRESS_ISSUE"
        self.store=Store(self.tmp.name)
        self.service=Service(self.store,self.fake.client)
        self.cid,_=self.service.start("AWB_TEST","sandbox-test-key")

    def tearDown(self):
        self.tmp.cleanup()

    def send(self,text):
        return self.service.turn(self.cid,text)

    def rejections(self):
        return [json.loads(e["detail"]) for e in self.store.timeline(self.cid) if e["event"]=="PINCODE_REJECTED"]

    def first(self,pin):
        return self.send(f"Flat 12, Sample Avenue, near Library, pincode {pin}")

    def test_reported_pins_route_to_review_after_restart(self):
        self.assertEqual(self.first("506371"),[tr("en","invalid_pin")])
        self.service=Service(Store(self.tmp.name),self.fake.client)
        self.assertEqual(self.send("522918"),[tr("en","invalid_pin")])
        self.assertEqual(self.send("522019"),[tr("en","pin_review")])
        c=self.store.get(self.cid)
        self.assertEqual(c["state"],"human_review")
        self.assertEqual(c["proposal"]["payload"]["landmark"],"Library")
        self.assertIsNone(c["resolved_at"])
        self.assertEqual(self.fake.events,[])
        self.assertEqual(self.send("560038"),[])
        self.assertEqual(self.send("yes"),[])
        self.assertEqual([r["attempt"] for r in self.rejections()],[1,2,3])
        self.assertEqual({r["reason"] for r in self.rejections()},{"NOT_SERVICEABLE"})
        self.assertEqual(sum(e["event"]=="PINCODE_REVIEW_REQUIRED" for e in self.store.timeline(self.cid)),1)
        self.assertNotIn("506371",json.dumps(self.store.timeline(self.cid)))

    def test_correct_third_pin_still_confirms_and_writes_once(self):
        self.first("506371")
        self.send("522918")
        self.assertIn("Please confirm",self.send("560038")[0])
        self.assertEqual(self.fake.events,[])
        self.send("yes")
        self.send("yes")
        self.assertEqual(self.fake.events,["address"])
        self.assertEqual(self.fake.ship["address"]["pincode"],"560038")
        self.assertEqual(len(self.rejections()),2)

    def test_malformed_pins_and_valid_unserviceable_both_count(self):
        self.assertEqual(self.first("12345"),[tr("en","bad_pin_format")])
        self.assertEqual(self.send("000000"),[tr("en","invalid_pin")])
        self.assertEqual(self.send("1234567"),[tr("en","pin_review")])
        self.assertEqual([r["reason"] for r in self.rejections()],["INVALID_FORMAT","NOT_SERVICEABLE","INVALID_FORMAT"])
        self.assertEqual(self.fake.events,[])

    def test_chat_duplicate_request_not_counted_and_composer_closes(self):
        with TestClient(create_app(self.service,False)) as api:
            h={"Authorization":"Bearer "+sign(self.store,self.cid)}
            first={"text":"Flat 12, Sample Avenue, near Library, 506371","request_id":str(uuid.uuid4())}
            self.assertEqual(api.post("/api/chat/messages",headers=h,json=first).status_code,200)
            self.assertEqual(api.post("/api/chat/messages",headers=h,json=first).status_code,200)
            self.assertEqual(len(self.rejections()),1)
            for pin in ("522918","522019"):
                r=api.post("/api/chat/messages",headers=h,json={"text":pin,"request_id":str(uuid.uuid4())})
                self.assertEqual(r.status_code,200)
            self.assertEqual(r.json()["state"],"human_review")
            self.assertFalse(r.json()["can_message"])
            self.assertTrue(r.json()["can_opt_out"])
            self.assertEqual(api.post("/api/chat/messages",headers=h,json={"text":"560038","request_id":str(uuid.uuid4())}).status_code,409)
            self.assertEqual(api.post("/api/chat/messages",headers=h,json={"text":"STOP","request_id":str(uuid.uuid4())}).json()["state"],"opted_out")
            self.assertEqual(self.fake.events,["opt-out"])

    def test_transport_failure_not_counted_as_rejection(self):
        original=self.fake.handler
        def down(request):
            if request.url.path.startswith("/v1/pincodes/"):
                return httpx.Response(500,json={"code":"SERVICE_FAILURE"})
            return original(request)
        self.fake.handler=down
        self.assertEqual(self.first("560038"),[tr("en","pending")])
        self.assertEqual(self.rejections(),[])
        self.assertEqual(self.store.get(self.cid)["state"],"collecting")
        self.fake.handler=original
        self.assertIn("Please confirm",self.send("560038")[0])
        self.assertEqual(self.fake.events,[])
