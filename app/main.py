from __future__ import annotations
import os,re,uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from .chat import chat_router, WEB, sign
from .ops import ops_router
from .public_demo import public_demo_router
from pydantic import BaseModel, Field, SecretStr
from .store import Store
from .service import Service, NotFound, Conflict
from .tms import TmsClient, TmsError
from .intent import configured_provider
from .policy import BrandPolicies
from .worker import Worker, WorkerConfig, enabled as flag, REASONS
from .agent import LANGS

class StartRequest(BaseModel):
    awb: str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    tms_api_key: SecretStr

class PlaygroundRequest(BaseModel):
    tms_api_key:SecretStr
    awb:str=Field(default="",max_length=100,pattern=r"^[A-Za-z0-9_-]*$")
    reason:str="CUSTOMER_NOT_REACHABLE"
    language:str="en"
    request_id:uuid.UUID

class MessageRequest(BaseModel):
    text: str=Field(min_length=1,max_length=3000)

def create_app(service=None,enable_eval=None,worker_config=None,*,demo_enabled=None,demo_token=None,demo_tms_key=None,ops_enabled=None,ops_token=None,ops_tms_key=None,public_demo_enabled=None,public_demo_key=None):
    # Injectable service makes HTTP contract tests independent of the live TMS.
    @asynccontextmanager
    async def lifespan(app):
        provider=configured_provider() if service is None else None
        app.state.service=service or Service(Store(os.getenv("STATE_DIR",".state"),os.getenv("DATA_ENCRYPTION_KEY") or None),intent_provider=provider,brand_policies=BrandPolicies.from_env())
        config=worker_config if worker_config is not None else (WorkerConfig.from_env() if service is None and flag("ENABLE_BACKGROUND_WORKER") else None)
        worker=Worker(app.state.service,config) if config else None
        app.state.worker=worker
        if worker:worker.start()
        try:yield
        finally:
            if worker:worker.stop()
            if provider:provider.close()
    app=FastAPI(title="Dellivery NDR Rescue",version="0.6.0",lifespan=lifespan)
    enabled=enable_eval if enable_eval is not None else os.getenv("ENABLE_EVAL_API","false").lower() in ("1","true","yes")
    demo_on=flag("ENABLE_CHAT_DEMO") if demo_enabled is None and service is None else bool(demo_enabled)
    app.include_router(chat_router(demo_enabled=demo_on,demo_token=demo_token or os.getenv("DEMO_ACCESS_TOKEN"),tms_key=demo_tms_key or os.getenv("TMS_API_KEY")))
    ops_on=flag("ENABLE_OPS_CONSOLE") if ops_enabled is None and service is None else bool(ops_enabled)
    app.include_router(ops_router(enabled=ops_on,token=ops_token or os.getenv("OPS_ACCESS_TOKEN"),tms_key=ops_tms_key or os.getenv("TMS_API_KEY")))
    public_on=flag("ENABLE_PUBLIC_DEMO") if public_demo_enabled is None and service is None else bool(public_demo_enabled)
    app.include_router(public_demo_router(enabled=public_on,key=public_demo_key or os.getenv("PUBLIC_DEMO_TMS_API_KEY"),
        operator_keys=(os.getenv("TMS_API_KEY"),demo_tms_key,ops_tms_key)))
    app.mount("/assets",StaticFiles(directory=WEB),name="assets")
    @app.middleware("http")
    async def private_api_headers(request,call_next):
        response=await call_next(request)
        if request.url.path.startswith(("/api/chat","/api/demo","/api/ops","/api/eval","/api/public-demo")):
            response.headers["Cache-Control"]="no-store"
            response.headers["Referrer-Policy"]="no-referrer"
        return response
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Avoid echoing raw credentials or customer text in validation errors.
        return JSONResponse(status_code=422,content={"detail":"Invalid request fields"})
    @app.get("/healthz")
    def health():
        worker=app.state.worker
        return {"status":"ok","eval_enabled":enabled,"demo_enabled":demo_on,"ops_enabled":ops_on,"public_demo_enabled":public_on,"background":worker.health() if worker else {"enabled":False}}

    def handle(e):
        if isinstance(e,NotFound): return HTTPException(404,"Open conversation or NDR not found")
        if isinstance(e,Conflict): return HTTPException(409,"Shipment already resolved")
        if isinstance(e,TmsError): return HTTPException(401 if e.status==401 else 503,"TMS request failed: "+e.code)
        return HTTPException(500,"Unexpected error")
    if enabled:
        @app.get("/eval-playground",include_in_schema=False)
        def eval_page():
            return FileResponse(WEB/"eval.html",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
        @app.post("/api/eval/playground")
        def eval_playground(req:PlaygroundRequest):
            # Separate opt-in route for evaluators with their own sandbox tenant key.
            # It never uses the operator's configured tenant or exposes API keys.
            key=req.tms_api_key.get_secret_value()
            if not key or req.reason not in REASONS or req.language not in LANGS:
                raise HTTPException(422,"Invalid sandbox request")
            svc=app.state.service
            try:
                awb=req.awb
                if not awb:
                    client=svc.client_factory(key)
                    try:
                        ndr=client.request("POST","/v1/sandbox/ndr",payload={"reason_code":req.reason,"language":req.language,"customer_name":"Evaluation Demo"},
                            operation_id=svc.store.digest("eval-playground:"+key+":"+str(req.request_id)))
                        awb=ndr["awb"]
                    finally:client.close()
                cid,_=svc.start(awb,key)
                return {"chat_path":"/chat#"+sign(svc.store,cid)}
            except (NotFound,Conflict,TmsError) as e:raise handle(e) from None
        @app.post("/api/eval/conversations")
        def start(req:StartRequest):
            try:
                cid,msgs=app.state.service.start(req.awb,req.tms_api_key.get_secret_value())
                return {"conversation_id":cid,"messages":[{"text":m} for m in msgs]}
            except (NotFound,Conflict,TmsError) as e: raise handle(e) from None
        @app.post("/api/eval/conversations/{id}/messages")
        def message(id:str,req:MessageRequest):
            try: return {"messages":[{"text":m} for m in app.state.service.turn(id,req.text)]}
            except (NotFound,Conflict,TmsError) as e: raise handle(e) from None
    return app

app=create_app()
