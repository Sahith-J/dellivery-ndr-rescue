import unittest,tempfile,json
from datetime import date
import httpx
from app.store import Store
from app.service import Service
from app.intent import safe_context,OpenAICompatibleIntent
from tests.test_core import FakeTMS

class Phase2(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.fake=FakeTMS()
        self.s=Service(self.store,self.fake.client,clock=lambda:date(2026,12,21));self.cid=self.s.start("AWB_TEST","secret")[0]
    def tearDown(self):self.tmp.cleanup()
    def test_one_reminder_and_escalate(self):
        self.assertEqual(self.s.process_due_reminders("2099-01-01T00:00:00+00:00")["reminded"],1)
        self.assertEqual(self.s.process_due_reminders("2099-01-01T00:30:00+00:00")["reminded"],0)
        self.assertEqual(self.s.process_due_reminders("2099-01-01T01:30:00+00:00")["escalated"],1)
        self.assertEqual(self.store.get(self.cid)["state"],"human_review")
        self.assertEqual(sum(r["event"]=="REMINDER_SENT" for r in self.store.timeline(self.cid)),1)
    def test_stop_cancels_reminder(self):
        self.s.turn(self.cid,"STOP")
        self.assertEqual(self.s.process_due_reminders("2099-01-01T00:00:00+00:00")["reminded"],0)
    def test_invalid_pin_correction(self):
        self.s.turn(self.cid,"Full address: 42 Oak Lane, Blue gate ke paas, pin 12345")
        self.assertEqual(self.fake.events,[])
        self.s.turn(self.cid,"Sorry 560038")
        self.s.turn(self.cid,"yes")
        self.assertEqual(self.fake.events,["address"]);self.assertEqual(self.fake.ship["address"]["line1"],"42 Oak Lane")
    def test_slot_correction_requires_confirmation(self):
        self.s.turn(self.cid,"Tomorrow morning")
        self.s.turn(self.cid,"Actually afternoon")
        self.assertEqual(self.fake.events,[])
        self.s.turn(self.cid,"yes")
        self.assertEqual(self.fake.ship["next_attempt"],{"date":"2026-12-22","slot":"afternoon"})
    def test_no_write_for_offtopic(self):
        self.s.turn(self.cid,"What is the cricket score today?")
        self.assertEqual(self.fake.events,[])
    def test_allowlisted_model_context(self):
        c=safe_context("I am Kavya, please deliver later","en","CUSTOMER_NOT_REACHABLE")
        self.assertNotIn("kavya",c.tokens);self.assertIn("deliver",c.tokens)
        self.assertEqual(safe_context("My flat 44 on Oak Road, please deliver","en","ADDRESS_ISSUE").tokens,())
    def test_model_adapter_and_cost(self):
        received=[]
        def handler(r):
            received.append(json.loads(r.content));return httpx.Response(200,json={"choices":[{"message":{"content":"reattempt"}}],"usage":{"prompt_tokens":100,"completion_tokens":5}})
        p=OpenAICompatibleIntent("https://example.invalid/chat/completions","demo","demo",input_inr_per_million=100,output_inr_per_million=200,client=httpx.Client(transport=httpx.MockTransport(handler)))
        context=safe_context("Kavya please deliver later","en","CUSTOMER_NOT_REACHABLE")
        self.assertEqual(p.classify(context),"reattempt");self.assertNotIn("Kavya",json.dumps(received));self.assertAlmostEqual(p.metrics()["estimated_cost_inr"],.011)
    def test_model_cannot_confirm_write(self):
        class Model:
            def classify(self,ctx):return "rto"
        self.s.intent_provider=Model()
        self.s.turn(self.cid,"Please take away package")
        self.assertEqual(self.fake.events,[])
        self.assertEqual(self.store.get(self.cid)["state"],"awaiting_confirmation")
