"""Regression tests for partially supplied addresses (synthetic data only)."""
import tempfile
import unittest
import uuid
from datetime import date
from fastapi.testclient import TestClient
from app.agent import tr
from app.chat import sign
from app.main import create_app
from app.service import Service
from app.store import Store
from tests.test_core import FakeTMS


class AddressFollowup(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(self.tmp.name)
        self.fake=FakeTMS()
        self.fake.ndr["reason_code"]="ADDRESS_ISSUE"
        self.service=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21))
        self.cid,_=self.service.start("AWB_TEST","sandbox-test-key")

    def tearDown(self):
        self.tmp.cleanup()

    def send(self,text):
        return self.service.turn(self.cid,text)[0]

    def draft(self):
        return self.store.get(self.cid)["proposal"]["payload"]

    def test_multiturn_chat_and_restart(self):
        with TestClient(create_app(self.service,False)) as api:
            header={"Authorization":"Bearer "+sign(self.store,self.cid)}
            def send(text):
                result=api.post("/api/chat/messages",headers=header,json={"text":text,"request_id":str(uuid.uuid4())})
                self.assertEqual(result.status_code,200)
                return result.json()["messages"][-1]["text"]
            first=send("Example Garden, North District – 560038, India")
            self.assertIn("house/flat number",first)
            self.assertIn("landmark",first)
            second=send("Flat 601, Example Garden, North District – 560038, India")
            self.assertIn("a nearby landmark",second)
            self.assertNotIn("house/flat number",second)
            self.assertNotIn("six-digit",second)
            self.assertEqual(self.draft()["line1"],"Flat 601, Example Garden, North District, India")
            self.assertEqual(self.fake.events,[])
        # Reopen the DB to ensure the address draft survives an application restart.
        self.service=Service(Store(self.tmp.name),self.fake.client,clock=lambda:date(2026,12,21))
        self.assertIn("Please confirm",self.send("Example Community Hall"))
        self.assertEqual(self.fake.events,[])
        self.send("Yes, correct")
        self.assertEqual(self.fake.events,["address"])
        self.assertEqual(self.fake.ship["address"]["landmark"],"Example Community Hall")
        self.assertEqual(self.fake.ship["address"]["pincode"],"560038")

    def test_separate_number_preserves_locality(self):
        self.send("Example Garden, North District, 560038")
        self.assertIn("landmark",self.send("601"))
        self.assertEqual(self.draft()["line1"],"601, Example Garden, North District")
        self.assertIn("Please confirm",self.send("near Town Hall"))

    def test_missing_pin_only(self):
        self.assertNotIn("landmark",self.send("Flat 12, Sample Avenue, near Library"))
        self.assertIn("Please confirm",self.send("560038"))
        self.assertEqual(self.draft()["landmark"],"Library")

    def test_reject_unserviceable_then_keep_other_fields(self):
        self.assertEqual(self.send("Flat 12, Sample Avenue, near Library, 000000"),tr("en","invalid_pin"))
        self.assertEqual(self.draft()["landmark"],"Library")
        self.assertIn("Please confirm",self.send("560038"))
        self.assertEqual(self.fake.events,[])
        self.send("yes")
        self.assertEqual(self.fake.events,["address"])

    def test_acknowledgment_and_offtopic_not_landmark(self):
        self.send("Flat 12, Sample Avenue, 560038")
        self.assertIn("landmark",self.send("Thanks"))
        self.assertNotIn("landmark",self.draft())
        self.assertEqual(self.send("cricket score"),tr("en","redirect"))
        self.assertNotIn("landmark",self.draft())
        self.assertEqual(self.fake.events,[])

    def test_explicit_city_correction(self):
        self.send("Flat 12, Sample Avenue, 560038")
        self.assertIn("Please confirm",self.send("city: Bengaluru, near Library"))
        self.assertEqual(self.draft()["city"],"Bengaluru")
        self.assertEqual(self.fake.events,[])

    def test_localized_landmark_prompt(self):
        for text,word,lang in [
            ("Flat 12, नमूना रोड, 560038","लैंडमार्क","hi"),
            ("Flat 12, மாதிரி தெரு, 560038","அடையாள இடம்","ta"),
            ("Mera flat 12, Sample Avenue, 560038","landmark","hinglish"),
        ]:
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as tmp:
                fake=FakeTMS()
                svc=Service(Store(tmp),fake.client)
                cid,_=svc.start("AWB_TEST","test")
                reply=svc.turn(cid,text)[0]
                self.assertIn(word,reply)
                self.assertEqual(svc.store.get(cid)["lang"],lang)
                self.assertEqual(fake.events,[])
