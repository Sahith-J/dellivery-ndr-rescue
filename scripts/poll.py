"""Safe read-only pagination showcase; does not initiate customer outreach."""
import os
from app.tms import TmsClient
if __name__=="__main__":
    client=TmsClient(os.environ["TMS_API_KEY"])
    try:
        count=sum(1 for _ in client.iter_ndr())
        print(f"Read {count} open NDR event(s).")
    finally: client.close()
