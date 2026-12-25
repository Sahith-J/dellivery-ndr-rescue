"""SQLite pilot persistence; encrypted sensitive records and immutable write journal."""
from __future__ import annotations
import sqlite3, os, json, hashlib, hmac, uuid, threading
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from cryptography.fernet import Fernet

def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return str(uuid.uuid4())

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
 id TEXT PRIMARY KEY, tenant TEXT NOT NULL, ndr_id TEXT NOT NULL, awb TEXT NOT NULL,
 customer_hash TEXT NOT NULL, state TEXT NOT NULL, lang TEXT NOT NULL, owner TEXT NOT NULL DEFAULT 'agent',
 record BLOB NOT NULL, revision INTEGER NOT NULL DEFAULT 0, proposal BLOB,
 outcome TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, resolved_at TEXT,
 UNIQUE(tenant,ndr_id));
CREATE TABLE IF NOT EXISTS messages(
 id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
 sender TEXT NOT NULL, text BLOB NOT NULL, at TEXT NOT NULL, dedupe TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS operations(
 id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
 revision INTEGER NOT NULL, action TEXT NOT NULL, payload BLOB NOT NULL,
 state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
 result BLOB, error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(conversation_id,revision,action));
CREATE TABLE IF NOT EXISTS timeline(
 id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
 event TEXT NOT NULL, at TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS suppression(
 tenant TEXT NOT NULL, customer_hash TEXT NOT NULL, at TEXT NOT NULL,
 PRIMARY KEY(tenant,customer_hash));
"""
class Store:
    def __init__(self, state_dir, key=None):
        self.path=Path(state_dir); self.path.mkdir(parents=True,exist_ok=True,mode=0o700)
        key_file=self.path/"encryption.key"
        if not key:
            if not key_file.exists():
                try:
                    with os.fdopen(os.open(key_file,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f: f.write(Fernet.generate_key())
                except FileExistsError: pass
            key=key_file.read_bytes()
        self.key=key.encode() if isinstance(key,str) else key
        self.crypto=Fernet(self.key)
        self.db=self.path/"pilot.sqlite"
        self.lock=threading.RLock()
        with self.tx() as c: c.executescript(SCHEMA)
        os.chmod(self.db,0o600)

    def seal(self,value): return self.crypto.encrypt(json.dumps(value,ensure_ascii=False,sort_keys=True).encode())
    def unseal(self,value): return json.loads(self.crypto.decrypt(value)) if value is not None else None
    def digest(self,value): return hmac.new(self.key,value.encode(),hashlib.sha256).hexdigest()
    @contextmanager
    def tx(self):
        with self.lock:
            c=sqlite3.connect(self.db,timeout=30)
            c.row_factory=sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA journal_mode=WAL")
            try:
                c.execute("BEGIN IMMEDIATE")
                yield c
                c.commit()
            except Exception:
                c.rollback(); raise
            finally: c.close()
    def _event(self,c,cid,event,detail=None):
        c.execute("INSERT INTO timeline(conversation_id,event,at,detail) VALUES(?,?,?,?)",(cid,event,now(),json.dumps(detail or {})))
    def _message(self,c,cid,sender,text,dedupe=None):
        return c.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,?,?,?)",(uid(),cid,sender,self.seal(text),now(),dedupe)).rowcount == 1
    def get(self,cid):
        with self.tx() as c:
            r=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
            if not r: return None
            d=dict(r); d["record"]=self.unseal(d["record"]); d["proposal"]=self.unseal(d["proposal"]); return d
    def suppressed(self,tenant,customer_hash):
        with self.tx() as c: return bool(c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(tenant,customer_hash)).fetchone())
    def start(self,api_key,ndr,shipment,lang,greeting):
        tenant=self.digest(api_key); phone=str(ndr.get("customer",{}).get("phone") or ndr["awb"])
        customer_hash=self.digest("".join(x for x in phone if x.isdigit()) if phone.isdigit() or phone.startswith("+") else phone)
        with self.tx() as c:
            old=c.execute("SELECT id FROM conversations WHERE tenant=? AND ndr_id=?",(tenant,ndr["ndr_id"])).fetchone()
            if old: return old["id"],False
            cid=uid(); ts=now()
            opted=bool(shipment.get("opted_out")) or bool(c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(tenant,customer_hash)).fetchone())
            state="opted_out" if opted else "awaiting_reply"
            record={"api_key":api_key,"ndr":ndr}
            c.execute("INSERT INTO conversations(id,tenant,ndr_id,awb,customer_hash,state,lang,record,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,tenant,ndr["ndr_id"],ndr["awb"],customer_hash,state,lang,self.seal(record),ts,ts))
            self._event(c,cid,"NDR_INGESTED",{"reason":ndr["reason_code"]})
            if opted: self._event(c,cid,"OUTREACH_SUPPRESSED")
            else:
                self._message(c,cid,"agent",greeting,"greeting:"+cid)
                self._event(c,cid,"CUSTOMER_CONTACTED")
            return cid,True
    def messages(self,cid):
        with self.tx() as c:
            return [{"sender":r["sender"],"text":self.unseal(r["text"]),"at":r["at"]} for r in c.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY rowid",(cid,))]
    def timeline(self,cid):
        with self.tx() as c: return [dict(r) for r in c.execute("SELECT event,at,detail FROM timeline WHERE conversation_id=? ORDER BY id",(cid,))]
    def inbound(self,cid,text):
        with self.tx() as c:
            self._message(c,cid,"customer",text)
            self._event(c,cid,"CUSTOMER_MESSAGE")
    def reply(self,cid,text,*,state=None,lang=None,proposal=None,clear=False,outcome=None,dedupe=None):
        with self.tx() as c:
            if state: c.execute("UPDATE conversations SET state=?,updated_at=? WHERE id=?",(state,now(),cid))
            if lang: c.execute("UPDATE conversations SET lang=? WHERE id=?",(lang,cid))
            if proposal is not None:
                c.execute("UPDATE conversations SET proposal=?,revision=revision+1 WHERE id=?",(self.seal(proposal),cid))
            elif clear: c.execute("UPDATE conversations SET proposal=NULL WHERE id=?",(cid,))
            if outcome:
                c.execute("UPDATE conversations SET outcome=?,resolved_at=? WHERE id=?",(outcome,now(),cid))
            if text:
                self._message(c,cid,"agent",text,dedupe); self._event(c,cid,"AGENT_MESSAGE")
    def enqueue(self,cid,action,payload,revision,*,suppress=False):
        with self.tx() as c:
            r=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
            if suppress:
                c.execute("INSERT OR IGNORE INTO suppression VALUES(?,?,?)",(r["tenant"],r["customer_hash"],now()))
            old=c.execute("SELECT id FROM operations WHERE conversation_id=? AND revision=? AND action=?",(cid,revision,action)).fetchone()
            if old: return old["id"]
            oid=uid()
            c.execute("INSERT INTO operations(id,conversation_id,revision,action,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(oid,cid,revision,action,self.seal(payload),now(),now()))
            c.execute("UPDATE conversations SET state=?,updated_at=? WHERE id=?",("opted_out" if suppress else "write_pending",now(),cid))
            self._event(c,cid,"WRITE_ENQUEUED",{"action":action,"operation_id":oid})
            return oid
    def operation(self,oid):
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            if not r: return None
            d=dict(r); d["payload"]=self.unseal(d["payload"]); d["result"]=self.unseal(d["result"]); return d
    def pending(self,cid=None):
        with self.tx() as c:
            q="SELECT id FROM operations WHERE state IN ('pending','unknown')"; args=()
            if cid: q+=" AND conversation_id=?";args=(cid,)
            return [r["id"] for r in c.execute(q+" ORDER BY created_at",args)]
    def attempt(self,oid):
        with self.tx() as c:
            c.execute("UPDATE operations SET attempts=attempts+1,updated_at=? WHERE id=?",(now(),oid))
    def finish(self,oid,result,success_text):
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            if r["state"]=="applied": return False
            cid=r["conversation_id"]; action=r["action"]; state="opted_out" if action=="opt-out" else "resolved"
            current=c.execute("SELECT state FROM conversations WHERE id=?",(cid,)).fetchone()["state"]
            c.execute("UPDATE operations SET state='applied',result=?,updated_at=? WHERE id=?",(self.seal(result),now(),oid))
            emitted=False
            if current!="opted_out" or action=="opt-out":
                c.execute("UPDATE conversations SET state=?,outcome=?,resolved_at=?,updated_at=?,proposal=NULL WHERE id=?",(state,action,now(),now(),cid))
                if success_text: emitted=self._message(c,cid,"agent",success_text,"result:"+oid)
            self._event(c,cid,"TMS_WRITE_APPLIED",{"action":action,"operation_id":oid})
            return emitted
    def error(self,oid,error,uncertain):
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            c.execute("UPDATE operations SET state=?,error_code=?,updated_at=? WHERE id=?",("unknown" if uncertain else "rejected",error,now(),oid))
            if r["action"]!="opt-out":
                c.execute("UPDATE conversations SET state=?,updated_at=? WHERE id=?",("write_pending" if uncertain else "human_review",now(),r["conversation_id"]))
            self._event(c,r["conversation_id"],"TMS_WRITE_UNKNOWN" if uncertain else "TMS_WRITE_REJECTED",{"action":r["action"],"code":error,"operation_id":oid})

    def process_due_reminders(self,now_ts=None,reminder_text=None,reminder_minutes=45,handoff_minutes=60):
        """Atomic due-job step, safe to invoke repeatedly; no external delivery."""
        current=datetime.fromisoformat(now_ts or now())
        counts={"reminded":0,"escalated":0}
        with self.tx() as c:
            rows=c.execute("SELECT * FROM conversations WHERE state='awaiting_reply' AND owner='agent'").fetchall()
            for r in rows:
                cid=r["id"]
                if c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(r["tenant"],r["customer_hash"])).fetchone():continue
                if c.execute("SELECT 1 FROM messages WHERE conversation_id=? AND sender='customer'",(cid,)).fetchone():continue
                reminder=c.execute("SELECT at FROM timeline WHERE conversation_id=? AND event='REMINDER_SENT'",(cid,)).fetchone()
                if reminder:
                    if current >= datetime.fromisoformat(reminder["at"])+timedelta(minutes=handoff_minutes):
                        c.execute("UPDATE conversations SET state='human_review',updated_at=? WHERE id=?",(current.isoformat(),cid))
                        self._event(c,cid,"NO_REPLY_ESCALATED")
                        counts["escalated"]+=1
                elif current>=datetime.fromisoformat(r["created_at"])+timedelta(minutes=reminder_minutes):
                    self._message(c,cid,"agent",reminder_text(r["lang"]),"reminder:"+cid)
                    c.execute("INSERT INTO timeline(conversation_id,event,at,detail) VALUES(?,?,?,?)",(cid,"REMINDER_SENT",current.isoformat(),"{}"))
                    counts["reminded"]+=1
        return counts
