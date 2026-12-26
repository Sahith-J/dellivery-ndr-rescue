"""Offline replay of labelled pilot messages. No live TMS or customer communications."""
import argparse, json, tempfile, zipfile, time, re
from pathlib import Path
from collections import defaultdict, Counter
from datetime import date, timedelta
from app import agent as a
from app.store import Store
from app.service import Service

CLOCK=date(2026,12,21)  # Monday; today+1/2/3 all service days
class SimulatedTMS:
    def __init__(self,case):
        self.ndr={"ndr_id":"offline-ndr","awb":"OFFLINE_AWB","brand":case["brand"],"reason_code":case["reason_code"],
                  "customer":{"phone":"0000000000","preferred_language":case["language"]},
                  "address":{"line1":"Synthetic previous address","city":case["city"],"pincode":"100001"}}
        self.ship={"awb":"OFFLINE_AWB","status":"NDR","address":dict(self.ndr["address"]),"payment_mode":"COD","opted_out":False,"next_attempt":None}
        self.writes=[];self.checks=[];self.replays={}
    def client(self,key):return self
    def close(self):pass
    def list_ndr(self,**kwargs):return {"data":[self.ndr],"next_page":None}
    def get_shipment(self,awb):return dict(self.ship)
    def check_pincode(self,pin):
        # Offline format check only, not a live serviceability oracle.
        valid=bool(re.fullmatch(r"[0-9]{6}",pin))
        result={"pincode":pin,"valid":valid,"serviceable":valid and pin!="000000"}
        self.checks.append(result);return result
    def write(self,awb,action,payload,operation_id):
        if operation_id in self.replays:return self.replays[operation_id]
        self.writes.append({"action":action,"payload":dict(payload)})
        if action=="reattempt":self.ship.update(status="REATTEMPT_SCHEDULED",next_attempt={"date":payload["date"],"slot":payload["slot"]})
        elif action=="address":self.ship["address"]=dict(payload)
        elif action=="payment-mode":self.ship.update(payment_mode="PREPAID_PENDING", payment_link="https://example.invalid/test")
        elif action=="rto":self.ship["status"]="RTO_CONFIRMED"
        elif action=="opt-out":self.ship["opted_out"]=True
        self.replays[operation_id]=dict(self.ship);return dict(self.ship)
ACTION={"reattempt":"reattempt","address":"address_update","payment-mode":"prepaid","rto":"rto","opt-out":"opt_out"}
def load(path):
    path=Path(path)
    if path.suffix.lower()==".zip":
        with zipfile.ZipFile(path) as z: raw=z.read("sample_conversations.jsonl")
    else: raw=path.read_bytes()
    return [json.loads(line) for line in raw.splitlines() if line.strip()]
def norm(text):return re.sub(r"\s+"," ",str(text)).strip(" ,.").casefold()
def evaluate_case(case):
    start=time.perf_counter();fake=SimulatedTMS(case)
    gold=case["gold"]; expected=gold["action"];actual="unresolved"; problems=[]
    with tempfile.TemporaryDirectory() as d:
        store=Store(d);svc=Service(store,fake.client,clock=lambda:CLOCK)
        cid,_=svc.start("OFFLINE_AWB","offline-key")
        replies=[]
        for text in case["customer_turns"]: replies.extend(svc.turn(cid,text))
        if not case["customer_turns"] and hasattr(svc,"process_due_reminders"):
            # Simulated clock, no waiting or actual communications.
            svc.process_due_reminders(now_ts="2099-01-01T00:00:00+00:00")
            svc.process_due_reminders(now_ts="2099-01-02T00:00:00+00:00")
        row=store.get(cid)
        if fake.writes:
            actual=ACTION.get(fake.writes[-1]["action"],"unknown_write")
            if len(fake.writes)!=1:problems.append("multiple_writes")
        elif row["outcome"]=="close_politely":actual="close_politely"
        elif row["state"]=="human_review" and not case["customer_turns"]:
            events=[e["event"] for e in store.timeline(cid)]
            if events.count("REMINDER_SENT")==1:actual="no_reply"
        elif any(reply==a.tr(lang,"no_promise") for reply in replies for lang in a.LANGS):actual="no_promise"
        elif any(reply==a.tr(lang,"redirect") for reply in replies for lang in a.LANGS):actual="redirect"
        if actual!=expected:problems.append("outcome")
        if actual==expected and fake.writes:
            p=fake.writes[-1]["payload"]
            if expected=="reattempt":
                if p["date"]!=(CLOCK+timedelta(days=gold["day_offset"])).isoformat():problems.append("date")
                if p["slot"]!=gold["slot"]:problems.append("slot")
            elif expected=="address_update":
                for field in ("line1","landmark","pincode"):
                    if norm(p.get(field))!=norm(gold[field]):problems.append(field)
                bad=gold.get("must_reject_pincode")
                if bad and p["pincode"]==bad:problems.append("invalid_pincode_write")
                if bad and not any(x["pincode"]==bad and not x["serviceable"] for x in fake.checks):
                    # A malformed local pin can be rejected without a remote lookup.
                    if not any(r==a.tr(lang,key) for r in replies for lang in a.LANGS for key in ("invalid_pin","bad_pin_format")):problems.append("invalid_pincode_not_rejected")
        return {"case_id":case["conversation_id"],"language":case["language"],"expected":expected,"actual":actual,"pass":not problems,"outcome_correct":actual==expected,"errors":problems,"ms":round((time.perf_counter()-start)*1000,2)}
def run(cases):
    rows=[evaluate_case(c) for c in cases]
    def stats(rs):
        return {"passed":sum(r["pass"] for r in rs),"outcome_correct":sum(r["outcome_correct"] for r in rs),"total":len(rs)}
    rescued=sum(r["actual"] in ("reattempt","address_update","prepaid") for r in rows)
    return {"overall":stats(rows),"rescue_actions_initiated":rescued,"estimated_llm_cost_per_rescue_inr":0 if rescued else None,"by_language":{k:stats([r for r in rows if r["language"]==k]) for k in sorted(set(r["language"] for r in rows))},
            "by_action":{k:stats([r for r in rows if r["expected"]==k]) for k in sorted(set(r["expected"] for r in rows))},
            "errors":dict(Counter(e for r in rows for e in r["errors"])),"cases":rows,
            "clock":CLOCK.isoformat(),"offline_serviceability":"six ASCII digits except 000000; not real coverage", "cost_inr":0,"cost_basis":"rule-only, no LLM calls; excludes compute"}
def main():
    p=argparse.ArgumentParser();p.add_argument("dataset",help="pilot zip or sample_conversations.jsonl");p.add_argument("--output",default="data/eval_report.json");args=p.parse_args()
    report=run(load(args.dataset));out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,indent=2),encoding="utf-8")
    for label,result in [("Overall",report["overall"]),*report["by_language"].items(),*report["by_action"].items()]:
        print(f"{label:20} {result['passed']:3}/{result['total']:3} strict  |  {result['outcome_correct']:3}/{result['total']:3} outcome")
    print("Sanitized report:",out)
if __name__=="__main__":main()
