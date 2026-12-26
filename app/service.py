"""Single-process orchestration; persistent operation IDs survive process restarts."""
from __future__ import annotations
from collections import defaultdict
from datetime import date, datetime
import threading
from . import agent as a
from .tms import TmsClient,TmsError
from .intent import safe_context, ALLOWED
from .policy import BrandPolicies, DENIED

class NotFound(Exception): pass
class Conflict(Exception): pass

class Service:
    def __init__(self,store,client_factory=TmsClient,clock=a.today,intent_provider=None,brand_policies=None):
        self.store,self.client_factory,self.clock=store,client_factory,clock
        self.intent_provider=intent_provider
        self.brand_policies=brand_policies or BrandPolicies()
        self.guard=threading.Lock(); self.locks=defaultdict(threading.RLock)
    def lock(self,cid):
        with self.guard: return self.locks[cid]
    def start(self,awb,key):
        client=self.client_factory(key)
        try:
            entries=client.list_ndr(status=None,awb=awb)["data"]
            ndr=next((row for row in entries if row["awb"]==awb and row.get("status","open")=="open"),None)
            if not ndr: raise NotFound()
            shipment=client.get_shipment(awb)
            cid,created=self.start_from_event(key,ndr,shipment)
            current=self.store.get(cid)
            if current["state"]=="opted_out" or self.store.suppressed(current["tenant"],current["customer_hash"]): return cid,[]
            messages=self.store.messages(cid)
            return cid,[m["text"] for m in messages if m["sender"]=="agent"][:1] if (created or current["state"]=="awaiting_reply") else []
        finally:client.close()
    def start_from_event(self,key,ndr,shipment):
        if shipment.get("awb")!=ndr["awb"] or shipment.get("status")!="NDR":raise Conflict()
        lang=ndr.get("customer",{}).get("preferred_language") or "en"
        if lang not in a.LANGS:lang="en"
        policy=self.brand_policies.for_brand(ndr.get("brand",""))
        lang=policy.locale(lang)
        return self.store.start(key,ndr,shipment,lang,policy.greeting(ndr["reason_code"],lang))
    def ingest(self,key):
        client=self.client_factory(key)
        try:
            count=0
            for ndr in client.iter_ndr():
                # Phase 1: avoid sending from bulk ingestion until explicit enablement.
                # Dedicated eval start routes handle current shipment checks.
                count+=1
            return count
        finally:client.close()
    def execute(self,oid,*,background=False):
        op=self.store.operation(oid)
        if op["state"] not in ("pending","unknown"): return []
        c=self.store.get(op["conversation_id"]); lang=c["lang"]; action=op["action"]
        if action!="opt-out" and self.store.suppressed(c["tenant"],c["customer_hash"]):
            self.store.defer_operation(oid,"CUSTOMER_SUPPRESSED")
            return []
        client=self.client_factory(c["record"]["api_key"])
        try:
            if background and (op["state"]=="unknown" or op["attempts"]>0):
                try:
                    observed=client.get_shipment(c["awb"])
                    if self.reconciles(op,observed,c["awb"]):
                        reply=a.success(lang,action,op["payload"])
                        return [reply] if self.store.finish(oid,observed,reply,reconciled=True) else []
                except TmsError:
                    pass  # Use the original key only while the proposed action is still valid.
            if background and action=="reattempt" and not a.valid_date(date.fromisoformat(op["payload"]["date"]),self.clock()):
                self.store.defer_operation(oid,"STALE_REATTEMPT")
                return []
            self.store.attempt(oid)
            result=client.write(c["awb"],action,op["payload"],oid)
            if not self.matches(action,op["payload"],result,c["awb"]):
                raise TmsError(502,"WRITE_RESPONSE_MISMATCH",uncertain=True)
            reply=a.success(lang,action,op["payload"])
            return [reply] if self.store.finish(oid,result,reply) else []
        except TmsError as e:
            uncertain=e.uncertain or e.status==429 or e.status>=500
            self.store.error(oid,e.code,uncertain)
            if action=="opt-out":
                # Local suppression is immediate even if the upstream write is pending.
                msg=a.tr(lang,"stop")
                if not any(m["sender"]=="agent" and m["text"]==msg for m in self.store.messages(c["id"])):
                    self.store.reply(c["id"],msg,dedupe="result:"+oid)
                    return [msg]
                return []
            current=self.store.operation(oid)
            msg=a.tr(lang,"pending" if current["state"]=="unknown" else "review")
            dedupe=("pending:" if current["state"]=="unknown" else "review:")+oid
            emitted=self.store.reply(c["id"],msg,dedupe=dedupe)
            return [msg] if emitted else []
        finally:client.close()
    @staticmethod
    def matches(action,p,r,awb):
        if r.get("awb")!=awb: return False
        if action=="reattempt":return r.get("status")=="REATTEMPT_SCHEDULED" and r.get("next_attempt")=={"date":p["date"],"slot":p["slot"]}
        if action=="address":return all(r.get("address",{}).get(k)==v for k,v in p.items())
        if action=="payment-mode":return r.get("payment_mode")=="PREPAID_PENDING" and bool(r.get("payment_link"))
        if action=="rto":return r.get("status")=="RTO_CONFIRMED"
        if action=="opt-out":return r.get("opted_out") is True
        return False
    @classmethod
    def reconciles(cls,op,observed,awb):
        if not cls.matches(op["action"],op["payload"],observed,awb):return False
        event={"reattempt":"REATTEMPT_SCHEDULED","address":"ADDRESS_UPDATED","payment-mode":"PAYMENT_LINK_SENT","rto":"RTO_CONFIRMED","opt-out":"CUSTOMER_OPTED_OUT"}[op["action"]]
        created=datetime.fromisoformat(op["created_at"])
        for row in observed.get("timeline",[]):
            try:
                if row.get("event")==event and datetime.fromisoformat(row["at"].replace("Z","+00:00"))>=created:return True
            except (ValueError,TypeError,KeyError,AttributeError):continue
        return False
    def recover(self,*,due_only=False,limit=None,tenant=None):
        results={}
        for oid in self.store.pending(due_only=due_only,limit=None):
            op=self.store.operation(oid)
            c=self.store.get(op["conversation_id"])
            if tenant is not None and c["tenant"]!=tenant:continue
            if limit is not None and len(results)>=limit:break
            with self.lock(op["conversation_id"]):
                results[oid]=self.execute(oid,background=True)
        return results
    def process_due_reminders(self,now_ts=None,*,reminder_minutes=45,handoff_minutes=60,tenant=None):
        return self.store.process_due_reminders(now_ts=now_ts,reminder_text=lambda lang,brand:self.brand_policies.for_brand(brand).reminder(lang),reminder_minutes=reminder_minutes,handoff_minutes=handoff_minutes,tenant=tenant)
    def turn(self,cid,text):
        with self.lock(cid):
            c=self.store.get(cid)
            if not c: raise NotFound()
            policy=self.brand_policies.for_brand(c["record"]["ndr"].get("brand",""))
            detected=a.language(text,policy.locale(c["lang"]))
            lang=policy.locale(detected)
            if c["state"]=="opted_out" or self.store.suppressed(c["tenant"],c["customer_hash"]): return []
            if a.is_stop(text):
                # Safety/opt-out is independent of brand action and language policies.
                lang=detected
                self.store.inbound(cid,text)
                self.store.reply(cid,None,lang=lang)
                oid=self.store.enqueue(cid,"opt-out",{},c["revision"]+1,suppress=True)
                return self.execute(oid)
            if c["owner"]=="human" and c["state"]=="human_review":
                self.store.ops_human_inbound(cid,text,lang)
                return []
            if c["state"] in ("resolved","closed","human_review") or c["owner"]!="agent": return []
            public_turns=self.store.public_demo_turns(cid)
            if public_turns is not None and public_turns>=25:
                if c["state"]=="write_pending":return []  # Let the durable worker recover the pending write.
                msg={"en":"This public demo has reached its conversation limit. Thank you for testing.",
                     "hinglish":"Public demo ki message limit poori ho gayi. Dhanyavaad.",
                     "hi":"इस सार्वजनिक डेमो की संदेश सीमा पूरी हो गई है। धन्यवाद।",
                     "ta":"இந்த பொது டெமோவின் செய்தி வரம்பு முடிந்தது. நன்றி."}[lang]
                self.store.reply(cid,msg,state="closed",clear=True,lang=lang,outcome="demo_limit",audit_event="PUBLIC_DEMO_LIMIT")
                return [msg]
            self.store.inbound(cid,text)
            self.store.reply(cid,None,lang=lang)
            if c["state"]=="write_pending":
                pending=self.store.pending(cid,due_only=True)
                return self.execute(pending[0]) if pending else []
            if detected not in policy.languages:
                msg=policy.language_help(lang)
                self.store.reply(cid,msg,lang=lang)
                return [msg]
            prior=c["proposal"] or {}
            action=a.classify(text,c["record"]["ndr"]["reason_code"])
            def reply(msg,**kw):
                self.store.reply(cid,msg,lang=lang,**kw);return [msg]
            def policy_block(act):
                return reply(DENIED[lang],state="human_review",clear=True,
                             audit_event="BRAND_POLICY_BLOCKED",audit_detail={"action":act})
            if action=="abuse": return reply(a.tr(lang,"abuse"),state="closed",clear=True,outcome="close_politely")
            if action=="no_promise":return reply(policy.no_promise(lang))
            if a.is_no(text):return reply(a.tr(lang,"cancel"),state="awaiting_reply",clear=True)
            if a.is_yes(text) and c["state"]=="awaiting_confirmation" and prior:
                payload=prior["payload"]; act=prior["action"]
                if act not in policy.allowed_actions:return policy_block(act)
                if act=="reattempt" and not a.valid_date(date.fromisoformat(payload["date"]),self.clock()):
                    return reply(a.tr(lang,"invalid_date"),state="collecting",clear=True)
                oid=self.store.enqueue(cid,act,payload,c["revision"])
                return self.execute(oid)
            bare_landmark=(action=="unknown" and c["state"]=="collecting" and prior.get("action")=="address")
            if action=="unknown" and prior and c["state"]=="collecting":action=prior["action"]
            if action=="unknown" and public_turns is None and self.intent_provider and not prior and not a.is_yes(text):
                context=safe_context(text,lang,c["record"]["ndr"]["reason_code"])
                if context.tokens:
                    candidate=self.intent_provider.classify(context)
                    if candidate in ALLOWED:action=candidate
            if action=="no_promise":return reply(policy.no_promise(lang))
            if action in ("unknown","redirect"):return reply(policy.redirect(lang))
            if action not in policy.allowed_actions:return policy_block(action)
            old=prior.get("payload",{}) if prior.get("action")==action else {}
            if action=="reattempt":
                d=a.read_date(text.lower(),self.clock())
                if d is None and old.get("date"): d=date.fromisoformat(old["date"])
                slot=a.read_slot(text.lower()) or old.get("slot")
                if d is not None and not a.valid_date(d,self.clock()):
                    return reply(a.tr(lang,"invalid_date"),state="collecting",proposal={"action":action,"payload":({"slot":slot} if slot else {})})
                payload={**({"date":d.isoformat()} if d else {}),**({"slot":slot} if slot else {})}
                if not d or not slot:return reply(a.tr(lang,"date"),state="collecting",proposal={"action":action,"payload":payload})
                payload["note"]="Customer confirmed via chat"
            elif action=="address":
                payload=a.parse_address(text,old,c["record"]["ndr"]["address"]["city"],allow_bare_landmark=bare_landmark)
                if payload.get("pincode") and not (len(payload["pincode"])==6 and payload["pincode"].isascii() and payload["pincode"].isdigit()):
                    payload.pop("pincode",None)
                    return [self.store.reject_pincode(cid,payload,lang,"INVALID_FORMAT",a.tr(lang,"bad_pin_format"),a.tr(lang,"pin_review"))]
                if a.missing_address(payload):
                    return reply(a.address_followup(lang,payload),state="collecting",proposal={"action":action,"payload":payload})
                client=self.client_factory(c["record"]["api_key"])
                try: check=client.check_pincode(payload["pincode"])
                except TmsError:return reply(a.tr(lang,"pending"),state="collecting",proposal={"action":action,"payload":payload})
                finally:client.close()
                if not (check.get("valid") and check.get("serviceable")):
                    payload.pop("pincode",None)
                    code="NOT_SERVICEABLE" if check.get("valid") else "INVALID_PINCODE"
                    template="invalid_pin" if check.get("valid") else "bad_pin_format"
                    return [self.store.reject_pincode(cid,payload,lang,code,a.tr(lang,template),a.tr(lang,"pin_review"))]
            elif action=="payment-mode":payload={"mode":"prepaid"}
            elif action=="rto":payload={"reason":"Customer confirmed return"}
            else:return reply(a.tr(lang,"redirect"))
            return reply(policy.decorate(lang,a.confirmation(lang,action,payload)),state="awaiting_confirmation",proposal={"action":action,"payload":payload})
