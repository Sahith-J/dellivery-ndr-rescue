"""Create dedicated test tenant. Prints key once to the local terminal; never commit it."""
import json,uuid,urllib.request
from app.tms import BASE_URL
if __name__=="__main__":
    req=urllib.request.Request(BASE_URL+"/v1/sandbox/tenants",data=json.dumps({"name":"ndr-rescue-dev-"+uuid.uuid4().hex[:8]}).encode(),headers={"Content-Type":"application/json"},method="POST")
    with urllib.request.urlopen(req,timeout=20) as response: print(json.dumps(json.load(response),indent=2))
