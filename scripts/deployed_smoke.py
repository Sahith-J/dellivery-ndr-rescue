"""Check a deployment. --live creates one fresh synthetic NDR in your dedicated tenant."""
import argparse,os,uuid
from datetime import timedelta
from urllib.parse import urlsplit
import httpx
from app.agent import today
from app.tms import TmsClient

def smoke(base,live=False):
    url=urlsplit(base)
    if url.scheme not in ("http","https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Provide a clean deployment origin, not credentials or a chat link")
    if url.scheme!="https" and url.hostname not in ("127.0.0.1","localhost"):
        raise ValueError("Use HTTPS for any remote deployment")
    with httpx.Client(base_url=base.rstrip("/"),timeout=90,follow_redirects=False) as api:
        health=api.get("/healthz")
        assert health.status_code==200 and health.json().get("status")=="ok","Health check failed"
        assert health.json().get("eval_enabled") is True,"ENABLE_EVAL_API must be true for evaluator"
        assert api.get("/").status_code==200,"Public landing unavailable"
        print("PASS: deployed health, landing and evaluator flag")
        if not live:return
        key=os.environ.get("TMS_API_KEY")
        if not key:raise ValueError("Set TMS_API_KEY to your own dedicated sandbox key")
        client=TmsClient(key)
        try:
            ndr=client.request("POST","/v1/sandbox/ndr",payload={"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en","customer_name":"Deployment Smoke"},operation_id=str(uuid.uuid4()))
            awb=ndr["awb"]
            response=api.post("/api/eval/conversations",json={"awb":awb,"tms_api_key":key})
            assert response.status_code==200,"Eval start failed"
            d=response.json()
            assert set(d)=={"conversation_id","messages"} and d["messages"]
            cid=d["conversation_id"]
            path=f"/api/eval/conversations/{cid}/messages"
            day=today()+timedelta(days=1)
            if day.weekday()==6:day+=timedelta(days=1)
            response=api.post(path,json={"text":day.isoformat()+" morning"})
            assert response.status_code==200 and response.json().get("messages"),"Proposal failed"
            response=api.post(path,json={"text":"Yes, correct"})
            assert response.status_code==200,"Confirmation failed"
            response=api.post(path,json={"text":"Yes, correct"})
            assert response.status_code==200 and response.json()=={"messages":[]},"Duplicate confirmation was not idempotent"
            shipment=client.get_shipment(awb)
            assert shipment["status"]=="REATTEMPT_SCHEDULED"
            assert shipment["next_attempt"]=={"date":day.isoformat(),"slot":"morning"}
            assert sum(e["event"]=="REATTEMPT_SCHEDULED" for e in shipment["timeline"])==1
            print("PASS: deployed exact evaluator hooks, confirmed sandbox write and single timeline event")
        finally:client.close()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("base_url");p.add_argument("--live",action="store_true");args=p.parse_args()
    smoke(args.base_url,args.live)
