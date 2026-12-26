"""TMS network boundary. Never log request, response, credentials or addresses."""
from __future__ import annotations
import hashlib
import random
import re
import time
import threading
from collections import defaultdict, deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Iterator
import httpx

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
ACTIONS = {"reattempt", "address", "payment-mode", "rto", "opt-out"}

class TmsError(Exception):
    def __init__(self, status: int, code: str, *, uncertain: bool = False):
        super().__init__(f"TMS {status} {code}")
        self.status, self.code, self.uncertain = status, code, uncertain

class RateLimiter:
    """Per-key rolling window shared by all clients in one process."""
    def __init__(self, limit=30, window=60.0, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.window, self.clock, self.sleep = limit, window, clock, sleep
        self.lock = threading.Lock()
        self.timestamps = defaultdict(deque)
        self.cooldowns = defaultdict(float)

    def acquire(self, key: str):
        while True:
            with self.lock:
                now = self.clock()
                times = self.timestamps[key]
                while times and now - times[0] >= self.window:
                    times.popleft()
                wait = max(0., self.cooldowns[key] - now)
                if len(times) >= self.limit:
                    wait = max(wait, times[0] + self.window - now)
                if wait <= 0:
                    times.append(now)
                    return
            self.sleep(wait)

    def cooldown(self, key, seconds):
        with self.lock:
            self.cooldowns[key] = max(self.cooldowns[key], self.clock()+seconds)

LIMITER = RateLimiter()

def retry_after(value: str | None) -> float:
    if value:
        try:
            return max(0, float(value))
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return 60.

class TmsClient:
    def __init__(self, api_key: str, *, client=None, limiter=LIMITER, sleep=time.sleep,
                 attempts=4):
        if not api_key:
            raise ValueError("TMS API key required")
        self.api_key = api_key
        self.identity = hashlib.sha256(api_key.encode()).hexdigest()
        self.client = client or httpx.Client(base_url=BASE_URL, timeout=httpx.Timeout(12, connect=4))
        self.limiter, self.sleep, self.attempts = limiter, sleep, attempts

    def close(self):
        self.client.close()

    def request(self, method, path, *, params=None, payload=None, operation_id=None):
        if method == "POST" and not operation_id:
            raise ValueError("A stable operation ID is mandatory for writes")
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if operation_id: headers["Idempotency-Key"] = operation_id
        last = None
        for attempt in range(self.attempts):
            self.limiter.acquire(self.identity)
            try:
                response = self.client.request(method, path, params=params, json=payload, headers=headers)
                if response.is_success:
                    try:
                        value = response.json()
                        if not isinstance(value, dict): raise ValueError()
                        return value
                    except ValueError:
                        last = TmsError(502, "INVALID_RESPONSE", uncertain=method=="POST")
                else:
                    try:
                        code = response.json().get("error", {}).get("code", "HTTP_ERROR")
                    except (ValueError, AttributeError):
                        code = "HTTP_ERROR"
                    if not isinstance(code,str) or not re.fullmatch(r"[A-Z0-9_]{1,64}",code):
                        code="HTTP_ERROR"
                    status = response.status_code
                    last = TmsError(status, code, uncertain=method=="POST" and status>=500)
                    if status == 429:
                        self.limiter.cooldown(self.identity, retry_after(response.headers.get("Retry-After")))
                    elif status < 500:
                        raise last
            except httpx.TransportError:
                last = TmsError(503, "TRANSPORT_ERROR", uncertain=method=="POST")
            if attempt+1 < self.attempts:
                self.sleep(min(8, 2**attempt) + random.uniform(0,.25))
        raise last or TmsError(503,"RETRY_EXHAUSTED", uncertain=method=="POST")

    def list_ndr(self, *, status="open", page=1, per_page=50, awb=None):
        params = {"page":page, "per_page":per_page}
        if status is not None: params["status"]=status
        if awb: params["awb"]=awb
        return self.request("GET","/v1/ndr",params=params)

    def iter_ndr(self, status="open") -> Iterator[dict]:
        page, seen = 1, set()
        while page is not None:
            if page in seen: raise TmsError(502,"PAGINATION_LOOP")
            seen.add(page)
            result = self.list_ndr(status=status, page=page)
            yield from result["data"]
            page = result["next_page"]

    def get_shipment(self, awb):
        return self.request("GET", f"/v1/shipments/{awb}")

    def check_pincode(self, pin):
        if len(pin)!=6 or not pin.isascii() or not pin.isdigit():
            return {"pincode":pin,"valid":False,"serviceable":False}
        return self.request("GET",f"/v1/pincodes/{pin}")

    def write(self, awb, action, payload, operation_id):
        if action not in ACTIONS: raise ValueError("Unsupported action")
        return self.request("POST",f"/v1/shipments/{awb}/{action}",payload=payload,operation_id=operation_id)
