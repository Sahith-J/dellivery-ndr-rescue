"""Explicit sandbox-only synthetic NDR test. No secret or raw PII printed."""
import os,uuid,tempfile
from datetime import timedelta
from app.store import Store
from app.service import Service
from app.agent import today
from app.tms import TmsClient
from app.main import create_app
from fastapi.testclient import TestClient

def main():
    key=os.environ["TMS_API_KEY"]
    client=TmsClient(key)
    try:
        ndr=client.request("POST","/v1/sandbox/ndr",payload={"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en","customer_name":"Synthetic Test"},operation_id=str(uuid.uuid4()))
        awb=ndr["awb"]
        with tempfile.TemporaryDirectory() as d:
            svc=Service(Store(d))
            with TestClient(create_app(svc,True)) as api:
                start=api.post("/api/eval/conversations",json={"awb":awb,"tms_api_key":key})
                assert start.status_code==200,start.status_code
                cid=start.json()["conversation_id"]
                day=today()+timedelta(days=1)
                if day.weekday()==6:day+=timedelta(days=1)
                path=f"/api/eval/conversations/{cid}/messages"
                proposal=api.post(path,json={"text":f"{day.isoformat()} morning"})
                assert proposal.status_code==200
                confirm=api.post(path,json={"text":"Yes, correct"})
                assert confirm.status_code==200
                duplicate=api.post(path,json={"text":"Yes, correct"})
                assert duplicate.json()=={"messages":[]}
                result=client.get_shipment(awb)
                assert result["status"]=="REATTEMPT_SCHEDULED"
                assert result["next_attempt"]=={"date":day.isoformat(),"slot":"morning"}
                assert sum(t["event"]=="REATTEMPT_SCHEDULED" for t in result["timeline"])==1
                print("PASS: exact eval hooks, actual sandbox reattempt, duplicate confirm produces one timeline event.")
    finally:client.close()
if __name__=="__main__":main()
