"""Offline server must be stopped. Run one bounded intake/recovery cycle."""
import json,os
from app.worker import Worker,WorkerConfig
from app.service import Service
from app.store import Store
if __name__=="__main__":
    service=Service(Store(os.getenv("STATE_DIR",".state"),os.getenv("DATA_ENCRYPTION_KEY") or None))
    worker=Worker(service,WorkerConfig.from_env())
    print(json.dumps(worker.run_once(),indent=2))
    print(json.dumps(worker.store.worker_counts(worker.tenant),indent=2))
