"""Run only when API is stopped; single-process milestone recovery command."""
import os
from app.store import Store
from app.service import Service
if __name__=="__main__":
    s=Service(Store(os.getenv("STATE_DIR",".state"),os.getenv("DATA_ENCRYPTION_KEY") or None))
    count=len(s.recover())
    print(f"Processed {count} pending operation(s).")
