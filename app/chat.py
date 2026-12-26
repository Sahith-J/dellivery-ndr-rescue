"""Customer chat capability URLs and protected sandbox demo launcher."""
from __future__ import annotations
import base64, hmac, json, os, secrets, time, uuid
from pathlib import Path
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .service import Conflict, NotFound
from .tms import TmsError
from .worker import REASONS
from .agent import LANGS
WEB=Path(__file__).parent/"web"
CHAT_TTL=24*60*60
TERMINAL={"resolved","closed","opted_out","human_review"}
def bearer(value):
    return value[7:] if value and value.startswith("Bearer ") else ""

def sign(store,cid,ttl=CHAT_TTL):
    payload=base64.urlsafe_b64encode(json.dumps({"cid":cid,"exp":int(time.time())+ttl,"nonce":secrets.token_urlsafe(12)},separators=(",",":")).encode()).decode().rstrip("=")
    return payload+"."+store.digest("customer-chat:"+payload)

def verify(store,authorization):
    token=bearer(authorization)
    try:
        payload,mac=token.split(".",1)
        if len(token)>2048 or not hmac.compare_digest(store.digest("customer-chat:"+payload),mac):raise ValueError()
        data=json.loads(base64.urlsafe_b64decode(payload+"="*((-len(payload))%4)))
        if data["exp"]<=int(time.time()) or not isinstance(data["cid"],str):raise ValueError()
        return data["cid"]
    except (ValueError,TypeError,KeyError,UnicodeError):
        raise HTTPException(401,"Invalid or expired chat link") from None

class ChatMessage(BaseModel):
    text:str=Field(min_length=1,max_length=3000)
    request_id:uuid.UUID
class DemoCreate(BaseModel):
    reason:str
    language:str="en"
    request_id:uuid.UUID

def snapshot(service,cid):
    store=service.store;c=store.get(cid)
    if not c:raise HTTPException(404,"Conversation not found")
    ndr=c["record"]["ndr"]
    state="opted_out" if store.suppressed(c["tenant"],c["customer_hash"]) else c["state"]
    # Only authorized chat sees its own messages; no name, phone, full AWB, address record, or API key.
    return {"conversation_id":cid,"state":state,"language":c["lang"],"owner":c["owner"],"outcome":c["outcome"],
            "brand":ndr.get("brand",""),"reason":ndr.get("reason_code",""),"awb_tail":c["awb"][-6:],
            "allowed_actions":list(service.brand_policies.for_brand(ndr.get("brand","")).allowed_actions),
            "can_message":state not in TERMINAL or (state=="human_review" and c["owner"]=="human"),
            "can_opt_out":state!="opted_out","messages":store.messages(cid)}

def chat_router(*,demo_enabled=False,demo_token=None,tms_key=None):
    if demo_enabled and (not demo_token or len(demo_token)<16 or not tms_key):
        raise ValueError("ENABLE_CHAT_DEMO requires DEMO_ACCESS_TOKEN (16+ chars) and TMS_API_KEY")
    router=APIRouter()
    def demo_auth(authorization):
        if not demo_enabled:raise HTTPException(404,"Not found")
        if not hmac.compare_digest(bearer(authorization).encode(),demo_token.encode()):raise HTTPException(401,"Demo access denied")
    def pages(name):
        return FileResponse(WEB/name,headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
            "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options":"nosniff"})
    @router.get("/",include_in_schema=False)
    def root():return pages("landing.html")
    @router.get("/chat",include_in_schema=False)
    def chat_page():return pages("chat.html")
    @router.get("/demo",include_in_schema=False)
    def demo_page():
        if not demo_enabled:raise HTTPException(404,"Not found")
        return pages("demo.html")
    @router.get("/api/chat")
    def get_chat(request:Request,authorization:str|None=Header(None)):
        service=request.app.state.service;cid=verify(service.store,authorization)
        return snapshot(service,cid)
    @router.post("/api/chat/messages")
    def message(body:ChatMessage,request:Request,authorization:str|None=Header(None)):
        service=request.app.state.service;store=service.store;cid=verify(store,authorization)
        text=body.text.strip()
        if not text:raise HTTPException(422,"Enter a message")
        with service.lock(cid):
            current=snapshot(service,cid)
            claim=store.claim_chat_request(cid,str(body.request_id),text)
            if claim=="done":return snapshot(service,cid)
            if claim!="claimed":raise HTTPException(409,"Message has already been submitted; refresh the chat before sending again")
            if not current["can_message"] and text.upper()!="STOP":
                store.finish_chat_request(cid,str(body.request_id),"rejected")
                raise HTTPException(409,"Conversation is closed or awaiting the desk")
            try:
                service.turn(cid,text)
                store.finish_chat_request(cid,str(body.request_id))
            except (NotFound,Conflict,TmsError):
                store.finish_chat_request(cid,str(body.request_id),"unknown")
                raise HTTPException(503,"Message may be pending; refresh the conversation") from None
            except Exception:
                store.finish_chat_request(cid,str(body.request_id),"unknown")
                raise HTTPException(503,"Unable to confirm message; refresh the conversation") from None
            return snapshot(service,cid)
    @router.get("/api/demo/conversations")
    def demo_list(request:Request,authorization:str|None=Header(None)):
        demo_auth(authorization);store=request.app.state.service.store
        return {"conversations":store.list_conversations(store.digest(tms_key))}
    @router.post("/api/demo/conversations/{cid}/link")
    def demo_link(cid:str,request:Request,authorization:str|None=Header(None)):
        demo_auth(authorization);store=request.app.state.service.store;c=store.get(cid)
        if not c or c["tenant"]!=store.digest(tms_key):raise HTTPException(404,"Conversation not found")
        return {"chat_path":"/chat#"+sign(store,cid)}
    @router.post("/api/demo/conversations")
    def demo_create(body:DemoCreate,request:Request,authorization:str|None=Header(None)):
        demo_auth(authorization)
        if body.reason not in REASONS or body.language not in LANGS:raise HTTPException(422,"Unsupported reason or language")
        service=request.app.state.service;client=service.client_factory(tms_key)
        try:
            ndr=client.request("POST","/v1/sandbox/ndr",payload={"reason_code":body.reason,"language":body.language,"customer_name":"Sandbox Demo"},operation_id=service.store.digest("demo-ndr:"+str(body.request_id)))
            cid,_=service.start(ndr["awb"],tms_key)
            return {"chat_path":"/chat#"+sign(service.store,cid)}
        except (Conflict,NotFound,TmsError):raise HTTPException(503,"Sandbox request failed; check the existing conversations before retrying") from None
        finally:client.close()
    return router
