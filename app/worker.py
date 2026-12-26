"""Opt-in, single-process background NDR intake and recovery.

The worker does not send external messages. Outreach/reminders become persistent chat
messages, ready for the customer web channel. One process shares the TMS limiter.
"""
from __future__ import annotations
import os, re, threading
from dataclasses import dataclass,field
from datetime import datetime,timezone,timedelta
from .tms import TmsError
from .service import Conflict

REASONS={"CUSTOMER_NOT_REACHABLE","ADDRESS_ISSUE","FUTURE_DELIVERY_REQUESTED","CUSTOMER_REFUSED","COD_NOT_READY"}
def enabled(name):return os.getenv(name,"false").lower() in ("1","true","yes")
def integer(name,default,lo,hi):
    val=int(os.getenv(name,str(default)))
    if not lo<=val<=hi:raise ValueError(f"{name} must be between {lo} and {hi}")
    return val
@dataclass(frozen=True)
class WorkerConfig:
    key:str=field(repr=False)
    interval:int=15
    import_batch:int=3
    max_age_minutes:int=120
    reminder_minutes:int=45
    handoff_minutes:int=60
    recover_batch:int=2
    poll_enabled:bool=True
    def __post_init__(self):
        if not self.key:raise ValueError("TMS_API_KEY is required for the background worker")
        if not 10<=self.interval<=3600 or not 1<=self.import_batch<=10 or not 0<=self.max_age_minutes<=525600:
            raise ValueError("Invalid worker interval or intake bounds")
        if min(self.reminder_minutes,self.handoff_minutes,self.recover_batch)<1:raise ValueError("Invalid reminder/recovery config")
    @classmethod
    def from_env(cls):
        return cls(os.getenv("TMS_API_KEY",""),integer("WORKER_INTERVAL_SECONDS",15,10,3600),
                   integer("WORKER_IMPORT_BATCH",3,1,10),integer("POLL_MAX_AGE_MINUTES",120,0,525600),
                   integer("REMINDER_MINUTES",45,1,1440),integer("HANDOFF_MINUTES",60,1,1440),
                   integer("WORKER_RECOVER_BATCH",2,1,10),os.getenv("WORKER_TMS_POLL_ENABLED","true").lower() in ("1","true","yes"))

class Worker:
    def __init__(self,service,config,clock=None):
        self.service,self.store,self.config=service,service.store,config
        self.tenant=self.store.digest(config.key)
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.stop_event=threading.Event();self.thread=None
        self._guard=threading.Lock();self._tick_lock=threading.Lock()
        self._last={"ticks":0,"last_tick_at":None,"last_error":None}

    def eligible(self,ndr):
        try:
            if not isinstance(ndr,dict) or ndr.get("status","open")!="open" or ndr["reason_code"] not in REASONS:return False
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",ndr["awb"]) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",ndr["ndr_id"]):return False
            if not isinstance(ndr.get("customer"),dict) or not isinstance(ndr.get("address"),dict) or not ndr["address"].get("city"):return False
            attempted=datetime.fromisoformat(ndr["attempted_at"].replace("Z","+00:00"))
            if attempted.tzinfo is None:return False
            if self.config.max_age_minutes and attempted<self.clock()-timedelta(minutes=self.config.max_age_minutes):return False
            return True
        except (KeyError,TypeError,ValueError,AttributeError):return False

    def poll_page(self):
        page=self.store.cursor(self.tenant)
        client=self.service.client_factory(self.config.key)
        try:
            data=client.list_ndr(status="open",page=page,per_page=50)
            next_page=data["next_page"]
            if next_page is not None and (not isinstance(next_page,int) or next_page<=page):raise TmsError(502,"PAGINATION_LOOP")
            events=[e for e in data["data"] if self.eligible(e)]
            return {"page":page,"next_page":next_page,"received":len(data["data"]),"eligible":len(events),"queued":self.store.enqueue_page(self.tenant,events,next_page)}
        finally:client.close()

    def import_due(self):
        counts={"imported":0,"existing":0,"skipped":0,"errors":0}
        items=self.store.inbox_due(self.tenant,self.config.import_batch)
        if not items:return counts
        client=self.service.client_factory(self.config.key)
        try:
            for item in items:
                if self.stop_event.is_set():break
                ndr=item["event"];nid=ndr["ndr_id"]
                if self.store.conversation_for_ndr(self.tenant,nid):
                    self.store.inbox_done(self.tenant,nid);counts["existing"]+=1;continue
                if not self.eligible(ndr):
                    self.store.inbox_done(self.tenant,nid,"skipped","EVENT_STALE");counts["skipped"]+=1;continue
                try:
                    shipment=client.get_shipment(ndr["awb"])
                    _,created=self.service.start_from_event(self.config.key,ndr,shipment)
                    self.store.inbox_done(self.tenant,nid)
                    counts["imported" if created else "existing"]+=1
                except Conflict:
                    self.store.inbox_done(self.tenant,nid,"skipped","SHIPMENT_NOT_OPEN");counts["skipped"]+=1
                except TmsError as e:
                    self.store.inbox_error(self.tenant,nid,e.code,retry=e.status==429 or e.status>=500)
                    counts["errors"]+=1
                    if e.status in (401,429):break
        finally:client.close()
        return counts

    def run_once(self):
        if not self._tick_lock.acquire(blocking=False):return {"busy":True}
        try:
            result={};errors=[]
            # Priority: time-sensitive customer status and outstanding writes before intake.
            tasks=(
                ("reminders",lambda:self.service.process_due_reminders(reminder_minutes=self.config.reminder_minutes,handoff_minutes=self.config.handoff_minutes,tenant=self.tenant)),
                ("recovery",lambda:{"processed":len(self.service.recover(due_only=True,limit=self.config.recover_batch,tenant=self.tenant))}),
            )
            if self.config.poll_enabled:tasks+=(("poll",self.poll_page),("import",self.import_due))
            for name,fn in tasks:
                if self.stop_event.is_set():break
                try:result[name]=fn()
                except TmsError as e:
                    # No exception string or response body in public worker metrics.
                    errors.append({"stage":name,"status":e.status})
                except Exception:
                    errors.append({"stage":name,"status":"internal"})
            result["errors"]=errors
            with self._guard:
                self._last={"ticks":self._last["ticks"]+1,"last_tick_at":self.clock().isoformat(),"last_error":errors or None,"last_result":result}
            return result
        finally:self._tick_lock.release()

    def _run(self):
        while not self.stop_event.is_set():
            self.run_once()
            self.stop_event.wait(self.config.interval)
    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop_event.clear()
        self.thread=threading.Thread(target=self._run,name="ndr-background",daemon=True)
        self.thread.start()
    def stop(self,timeout=30):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout)
        return not (self.thread and self.thread.is_alive())
    def health(self):
        with self._guard:return {"enabled":True,"running":bool(self.thread and self.thread.is_alive()),"poll_enabled":self.config.poll_enabled,**self._last}
