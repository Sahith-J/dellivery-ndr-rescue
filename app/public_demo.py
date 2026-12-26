"""Opt-in, quota-bounded public launcher; separate synthetic-only sandbox tenant."""
from __future__ import annotations
import hmac, threading, uuid
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from .chat import WEB, sign
from .worker import REASONS
from .agent import LANGS
from .service import Conflict, NotFound
from .tms import TmsError

class PublicDemoRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    reason:str="CUSTOMER_NOT_REACHABLE"
    language:str="en"
    request_id:uuid.UUID

def public_demo_router(*,enabled=False,key=None,operator_keys=()):
    if enabled and (not key or any(hmac.compare_digest(key.encode(),k.encode()) for k in operator_keys if k)):
        raise ValueError("Public demo requires a separate PUBLIC_DEMO_TMS_API_KEY, never the operator key")
    router=APIRouter()
    if not enabled:return router
    gate=threading.BoundedSemaphore(1)
    @router.get("/try",include_in_schema=False)
    def page():
        return FileResponse(WEB/"public-demo.html",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
            "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options":"nosniff"})
    @router.post("/api/public-demo/conversations")
    def create(req:PublicDemoRequest,request:Request):
        if req.reason not in REASONS or req.language not in LANGS:raise HTTPException(422,"Unsupported demo reason or language")
        if not gate.acquire(blocking=False):raise HTTPException(429,"Another demo is starting. Please retry shortly.")
        try:
            svc=request.app.state.service;store=svc.store
            rid=store.digest("public-demo-request:"+str(req.request_id))
            fingerprint=store.digest("public-demo-config:"+req.reason+":"+req.language+":"+key)
            state,cid=store.reserve_public_demo(rid,fingerprint)
            if state=="conflict":raise HTTPException(409,"Start a new demo request")
            if state=="limited":raise HTTPException(429,"Public demo quota reached. Try the evaluator playground with your own sandbox key.")
            if state=="existing":return {"chat_path":"/chat#"+sign(store,cid)}
            client=svc.client_factory(key)
            try:
                ndr=client.request("POST","/v1/sandbox/ndr",payload={"reason_code":req.reason,"language":req.language,"customer_name":"Public Sandbox Demo"},operation_id=store.digest("public-demo-create:"+rid))
                cid,_=svc.start(ndr["awb"],key)
                store.finish_public_demo(rid,cid)
                return {"chat_path":"/chat#"+sign(store,cid)}
            except (NotFound,Conflict,TmsError):raise HTTPException(503,"Sandbox temporarily unavailable. Retry this request or use your own sandbox key.") from None
            finally:client.close()
        finally:gate.release()
    return router
