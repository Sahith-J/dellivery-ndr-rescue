"""Authenticated, tenant-scoped pilot operations console. No raw TMS credentials in responses."""
from __future__ import annotations
import hmac,json,uuid
from datetime import datetime
from fastapi import APIRouter,Header,HTTPException,Request
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from . import agent as a
from .chat import WEB,bearer,sign
from .tms import TmsError

TAKEOVER={
    "en":"A member of our operations desk is now handling this chat.",
    "hinglish":"Ab operations desk ka ek member is chat mein aapki madad karega.",
    "hi":"अब संचालन डेस्क का एक सदस्य इस चैट में आपकी मदद करेगा।",
    "ta":"இப்போது செயல்பாட்டுக் குழுவின் ஒருவர் இந்த உரையாடலைக் கவனிப்பார்.",
}
STATES={"awaiting_reply","collecting","awaiting_confirmation","write_pending","resolved","human_review","closed","opted_out"}
TERMINAL={"resolved","closed","opted_out","write_pending"}
class QueueQuery(BaseModel):
    state:str=Field(default="",max_length=40)
    language:str=Field(default="",max_length=12)
    owner:str=Field(default="",max_length=12)
    reason:str=Field(default="",max_length=50)
    search:str=Field(default="",max_length=80)
    page:int=Field(default=1,ge=1)
    per_page:int=Field(default=25,ge=1,le=100)
class HumanReply(BaseModel):
    text:str=Field(min_length=1,max_length=3000)
    request_id:uuid.UUID

def metrics(rows):
    contacted=sum(r["contacted"] for r in rows)
    resolved=sum(bool(r["action_resolved_at"]) for r in rows)
    rescued=sum(r["rescue_initiated"] for r in rows)
    times=[max(0,(datetime.fromisoformat(r["action_resolved_at"])-datetime.fromisoformat(r["created_at"])).total_seconds()/60)
           for r in rows if r["action_resolved_at"]]
    return {"total":len(rows),"contacted":contacted,"responded":sum(r["responded"] for r in rows),
            "resolved":resolved,"rescue_initiated":rescued,"rescue_pct":round(100*rescued/contacted,1) if contacted else None,
            "avg_resolution_minutes":round(sum(times)/len(times),1) if times else None,
            "review":sum(r["state"]=="human_review" for r in rows),
            "write_pending":sum(r["state"]=="write_pending" for r in rows),
            "opted_out":sum(r["state"]=="opted_out" for r in rows)}

def ops_router(*,enabled=False,token=None,tms_key=None):
    if enabled and (not token or len(token)<16 or not tms_key):
        raise ValueError("ENABLE_OPS_CONSOLE requires OPS_ACCESS_TOKEN (16+ chars) and TMS_API_KEY")
    router=APIRouter()
    def auth(request,authorization):
        if not enabled:raise HTTPException(404,"Not found")
        if not hmac.compare_digest(bearer(authorization).encode(),token.encode()):raise HTTPException(401,"Operations access denied")
        svc=request.app.state.service
        return svc,svc.store.digest(tms_key)
    def scoped(svc,tenant,cid):
        c=svc.store.get(cid)
        if not c or c["tenant"]!=tenant:raise HTTPException(404,"Conversation not found")
        return c
    def check_result(result):
        if result=="not_found":raise HTTPException(404,"Conversation not found")
        if result=="unreconciled":raise HTTPException(409,"An unresolved TMS write needs review before automation can resume.")
        if result!="ok":raise HTTPException(409,"Action unavailable: check ownership, opt-out or delivery state.")
    def detail(svc,tenant,cid):
        c=scoped(svc,tenant,cid);store=svc.store;ndr=c["record"]["ndr"]
        journal=store.ops_journal(cid)
        blocked=any(o["state"] in ("pending","unknown","needs_review") for o in journal)
        state="opted_out" if store.suppressed(tenant,c["customer_hash"]) else c["state"]
        timeline=[{"event":e["event"],"at":e["at"],"detail":json.loads(e["detail"])} for e in store.timeline(cid)]
        return {"id":cid,"awb":c["awb"],"brand":ndr.get("brand",""),"reason":ndr.get("reason_code",""),
                "language":c["lang"],"state":state,"owner":c["owner"],"outcome":c["outcome"],"created_at":c["created_at"],
                "updated_at":c["updated_at"],"messages":store.messages(cid),"timeline":timeline,"journal":journal,
                "draft":c["proposal"],"brand_policy":svc.brand_policies.for_brand(ndr.get("brand","")).summary(),"can_takeover":state not in TERMINAL and c["owner"]=="agent",
                "can_resume":state=="human_review" and c["owner"]=="human" and not blocked,
                "can_reply":state=="human_review" and c["owner"]=="human","unreconciled_write":blocked}
    @router.get("/ops",include_in_schema=False)
    def page():
        if not enabled:raise HTTPException(404,"Not found")
        return FileResponse(WEB/"ops.html",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
            "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options":"nosniff"})
    @router.post("/api/ops/query")
    def queue(body:QueueQuery,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization)
        if (body.state and body.state not in STATES) or (body.language and body.language not in a.LANGS) or (body.owner and body.owner not in ("agent","human")):
            raise HTTPException(422,"Unsupported filter")
        rows=svc.store.ops_rows(tenant);q=body.search.strip().casefold()
        selected=[r for r in rows if (not body.state or body.state==r["state"])
                  and (not body.language or body.language==r["language"]) and (not body.owner or body.owner==r["owner"])
                  and (not body.reason or body.reason==r["reason"]) and (not q or q in (r["brand"]+" "+r["awb_tail"]).casefold())]
        pages=max(1,(len(selected)+body.per_page-1)//body.per_page)
        page=min(body.page,pages);start=(page-1)*body.per_page
        return {"metrics":metrics(rows),"rows":selected[start:start+body.per_page],"total":len(selected),"page":page,"pages":pages,
                "inbox":svc.store.worker_counts(tenant)["inbox"]}
    @router.get("/api/ops/conversations/{cid}")
    def view(cid:str,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization)
        with svc.lock(cid):return detail(svc,tenant,cid)
    @router.post("/api/ops/conversations/{cid}/takeover")
    def takeover(cid:str,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization)
        with svc.lock(cid):
            c=scoped(svc,tenant,cid)
            check_result(svc.store.ops_handoff(cid,tenant,takeover=True,text=TAKEOVER[c["lang"]]))
            return detail(svc,tenant,cid)
    @router.post("/api/ops/conversations/{cid}/resume")
    def resume(cid:str,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization)
        with svc.lock(cid):
            c=scoped(svc,tenant,cid)
            ndr=c["record"]["ndr"];policy=svc.brand_policies.for_brand(ndr.get("brand",""));lang=policy.locale(c["lang"])
            check_result(svc.store.ops_handoff(cid,tenant,takeover=False,text=policy.greeting(ndr["reason_code"],lang),lang=lang))
            return detail(svc,tenant,cid)
    @router.post("/api/ops/conversations/{cid}/messages")
    def human_reply(cid:str,body:HumanReply,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization);text=body.text.strip()
        if not text:raise HTTPException(422,"Enter a message")
        # This is an authorized human operator, not an automated promise or TMS mutation.
        with svc.lock(cid):
            scoped(svc,tenant,cid)
            check_result(svc.store.ops_human_reply(cid,tenant,text,str(body.request_id)))
            return detail(svc,tenant,cid)
    @router.post("/api/ops/conversations/{cid}/link")
    def link(cid:str,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization);scoped(svc,tenant,cid)
        return {"chat_path":"/chat#"+sign(svc.store,cid)}
    @router.post("/api/ops/conversations/{cid}/tms")
    def tms_snapshot(cid:str,request:Request,authorization:str|None=Header(None)):
        svc,tenant=auth(request,authorization);c=scoped(svc,tenant,cid)
        client=svc.client_factory(tms_key)
        try:
            result=client.get_shipment(c["awb"])
            # GET on demand only: no credentials, payment link, raw response or timeline details.
            return {"status":result.get("status"),"payment_mode":result.get("payment_mode"),"next_attempt":result.get("next_attempt"),
                    "opted_out":bool(result.get("opted_out")),"timeline":[{"event":e.get("event"),"at":e.get("at")} for e in result.get("timeline",[])]}
        except TmsError:raise HTTPException(503,"TMS read unavailable; retry later.") from None
        finally:client.close()
    return router
