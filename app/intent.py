"""Optional intent-only model fallback; no customer text, addresses, IDs or credentials in prompts.

Only allowlisted, generic lexical tokens and nonidentifying context are sent.
All extracted dates/slots/address fields remain deterministic and local.
"""
from __future__ import annotations
import os, re, threading
from dataclasses import dataclass
from typing import Protocol
import httpx

SAFE_TOKENS = frozenset("""
delivery deliver shipment package parcel order receive receiveagain attempt retry reschedule
available unavailable home away tomorrow today morning afternoon evening later early day after
cancel return refuse refused reject not never don't do want accept payment pay prepaid online cash card upi
address location wrong missing house flat building street road near landmark pin pincode changed update correct
refund discount free charge price offer promise help please yes no stop unsubscribe message contact
kal parso aaj subah dopahar shaam ghar nahi chahiye wapas bhejo dobara paise paisa galat
कल परसों आज सुबह दोपहर शाम घर नहीं चाहिए वापस भेजें पता लैंडमार्क पिनकोड ऑनलाइन नकद भुगतान रद्द छूट
நாளை இன்று காலை மதியம் மாலை வீடு வேண்டாம் முகவரி பின்கோடு பணம் ஆன்லைன் திருப்பி ரத்து தள்ளுபடி
""".split())
ALLOWED = frozenset({"reattempt","address","payment-mode","rto","redirect","no_promise","unknown"})
# No stop/confirmation/abuse from a model: deterministic safety checks govern these.
@dataclass(frozen=True)
class IntentContext:
    language: str
    reason: str
    tokens: tuple[str,...]
    def payload(self):
        return {"language":self.language,"reason":self.reason,"tokens":list(self.tokens)}

def safe_context(text:str,language:str,reason:str)->IntentContext:
    # Explicitly retain generic words only; drop every unknown word, digit and punctuation.
    # Never forward arbitrary masked strings, history, names, address components or IDs.
    # If the turn could contain an address, payment link, phone or identifying digits,
    # don't make a model call at all.
    if any(ch.isdigit() for ch in text) or re.search(r"https?://|@|\b(?:flat|house|apartment|street|landmark|pincode|address|pin)\b|पता|पिनकोड|முகவரி|பின்கோடு",text,re.I):
        return IntentContext(language,reason,())
    words=re.findall(r"[A-Za-z']+|[\u0900-\u097f]+|[\u0b80-\u0bff]+",text.casefold())
    allowed=tuple(w for w in words if w in SAFE_TOKENS)[:32]
    return IntentContext(language,reason,allowed)

class IntentProvider(Protocol):
    def classify(self,context:IntentContext)->str: ...

class OpenAICompatibleIntent:
    """Any configured OpenAI-compatible chat-completions endpoint. Optional, off by default."""
    def __init__(self,endpoint:str,api_key:str,model:str,*,input_inr_per_million=None,output_inr_per_million=None,client=None):
        if not endpoint.startswith("https://"): raise ValueError("Use a trusted HTTPS model endpoint")
        self.endpoint=endpoint;self._api_key=api_key;self.model=model
        self.input_rate=input_inr_per_million;self.output_rate=output_inr_per_million
        self.client=client or httpx.Client(timeout=8.0)
        self._lock=threading.Lock();self.calls=0;self.failures=0;self.input_tokens=0;self.output_tokens=0
    def classify(self,context):
        if not context.tokens:return "unknown"
        import json
        system=("You classify generic logistics tokens into exactly one label: "
                "reattempt, address, payment-mode, rto, redirect, no_promise, unknown. "
                "Never invent dates, address components, or confirmation. "
                "If insufficient information, answer unknown. Only output the label.")
        data={"model":self.model,"messages":[{"role":"system","content":system},{"role":"user","content":json.dumps(context.payload(),ensure_ascii=False)}],"temperature":0,"max_tokens":16}
        with self._lock:self.calls+=1
        try:
            r=self.client.post(self.endpoint,headers={"Authorization":"Bearer "+self._api_key},json=data)
            r.raise_for_status(); result=r.json();label=result["choices"][0]["message"]["content"].strip().lower()
            usage=result.get("usage") or {}
            with self._lock:
                self.input_tokens+=max(0,int(usage.get("prompt_tokens",0)));self.output_tokens+=max(0,int(usage.get("completion_tokens",0)))
            return label if label in ALLOWED else "unknown"
        except (httpx.HTTPError,ValueError,KeyError,TypeError,AttributeError,IndexError):
            with self._lock:self.failures+=1
            return "unknown"
    def metrics(self):
        with self._lock:
            cost=None if self.input_rate is None or self.output_rate is None else (self.input_tokens*self.input_rate+self.output_tokens*self.output_rate)/1e6
            return {"calls":self.calls,"failures":self.failures,"input_tokens":self.input_tokens,"output_tokens":self.output_tokens,"estimated_cost_inr":cost}
    def close(self):self.client.close()

def configured_provider():
    if os.getenv("ENABLE_LLM_FALLBACK","false").lower()!="true":return None
    endpoint,key,model=(os.getenv(k) for k in ("LLM_ENDPOINT","LLM_API_KEY","LLM_MODEL"))
    if not all((endpoint,key,model)):raise ValueError("LLM fallback requires endpoint, API key and model")
    def rate(name):
        val=os.getenv(name);return float(val) if val else None
    return OpenAICompatibleIntent(endpoint,key,model,input_inr_per_million=rate("LLM_INPUT_INR_PER_MILLION"),output_inr_per_million=rate("LLM_OUTPUT_INR_PER_MILLION"))
