from __future__ import annotations
import os,re
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr
from .store import Store
from .service import Service, NotFound, Conflict
from .tms import TmsClient, TmsError
from .intent import configured_provider

class StartRequest(BaseModel):
    awb: str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    tms_api_key: SecretStr

class MessageRequest(BaseModel):
    text: str=Field(min_length=1,max_length=3000)

def create_app(service=None,enable_eval=None):
    # Injectable service makes HTTP contract tests independent of the live TMS.
    @asynccontextmanager
    async def lifespan(app):
        provider=configured_provider() if service is None else None
        app.state.service=service or Service(Store(os.getenv("STATE_DIR",".state"),os.getenv("DATA_ENCRYPTION_KEY") or None),intent_provider=provider)
        try:yield
        finally:
            if provider:provider.close()
    app=FastAPI(title="Dellivery NDR Rescue",version="0.2.0",lifespan=lifespan)
    enabled=enable_eval if enable_eval is not None else os.getenv("ENABLE_EVAL_API","false").lower() in ("1","true","yes")
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Avoid echoing raw credentials or customer text in validation errors.
        return JSONResponse(status_code=422,content={"detail":"Invalid request fields"})
    @app.get("/healthz")
    def health(): return {"status":"ok","eval_enabled":enabled}
    def handle(e):
        if isinstance(e,NotFound): return HTTPException(404,"Open conversation or NDR not found")
        if isinstance(e,Conflict): return HTTPException(409,"Shipment already resolved")
        if isinstance(e,TmsError): return HTTPException(401 if e.status==401 else 503,"TMS request failed: "+e.code)
        return HTTPException(500,"Unexpected error")
    if enabled:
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
