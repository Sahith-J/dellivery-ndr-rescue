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
CREATE TABLE IF NOT EXISTS chat_requests(
 conversation_id TEXT NOT NULL REFERENCES conversations(id), request_id TEXT NOT NULL,
 text_digest TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(conversation_id,request_id));
CREATE TABLE IF NOT EXISTS ndr_inbox(
 tenant TEXT NOT NULL, ndr_id TEXT NOT NULL, awb TEXT NOT NULL, event BLOB NOT NULL,
 attempted_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
 next_retry_at TEXT, error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(tenant,ndr_id));
CREATE INDEX IF NOT EXISTS timeline_conversation_event ON timeline(conversation_id,event);
CREATE INDEX IF NOT EXISTS messages_conversation_sender ON messages(conversation_id,sender);
CREATE INDEX IF NOT EXISTS conversations_tenant_updated ON conversations(tenant,updated_at);
CREATE INDEX IF NOT EXISTS inbox_due ON ndr_inbox(tenant,state,next_retry_at,attempted_at);
CREATE TABLE IF NOT EXISTS poll_cursor(
 tenant TEXT PRIMARY KEY, next_page INTEGER NOT NULL DEFAULT 1, completed_scans INTEGER NOT NULL DEFAULT 0,
 updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS public_demo_requests(
 request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, created_at TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 1, conversation_id TEXT REFERENCES conversations(id));
CREATE INDEX IF NOT EXISTS public_demo_created ON public_demo_requests(created_at);
CREATE INDEX IF NOT EXISTS public_demo_conversation ON public_demo_requests(conversation_id);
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
        with self.tx() as c:
            c.executescript(SCHEMA)
            # Backward-compatible migration for Phase 1/2 SQLite databases.
            cols={row["name"] for row in c.execute("PRAGMA table_info(operations)")}
            if "next_retry_at" not in cols:
                c.execute("ALTER TABLE operations ADD COLUMN next_retry_at TEXT")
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
        digits="".join(x for x in phone if x.isdigit())
        customer_hash=self.digest(digits[-10:] if len(digits)>=10 else phone)
        with self.tx() as c:
            old=c.execute("SELECT id FROM conversations WHERE tenant=? AND ndr_id=?",(tenant,ndr["ndr_id"])).fetchone()
            if old: return old["id"],False
            cid=uid(); ts=now()
            if shipment.get("opted_out"):
                c.execute("INSERT OR IGNORE INTO suppression VALUES(?,?,?)",(tenant,customer_hash,ts))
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
    def reserve_public_demo(self,request_id,fingerprint,*,hourly=8,daily=30,total=300):
        """Atomic global quota, including unsuccessful reservations; no IP or raw key stored."""
        current=datetime.now(timezone.utc)
        with self.tx() as c:
            old=c.execute("SELECT * FROM public_demo_requests WHERE request_id=?",(request_id,)).fetchone()
            if old:
                if old["fingerprint"]!=fingerprint:return "conflict",None
                if old["conversation_id"]:return "existing",old["conversation_id"]
                if old["attempts"]>=3:return "limited",None
                c.execute("UPDATE public_demo_requests SET attempts=attempts+1 WHERE request_id=?",(request_id,))
                return "reserved",None
            for cutoff,limit in ((current-timedelta(hours=1),hourly),(current-timedelta(days=1),daily)):
                if c.execute("SELECT COUNT(*) FROM public_demo_requests WHERE created_at>=?",(cutoff.isoformat(),)).fetchone()[0]>=limit:return "limited",None
            if c.execute("SELECT COUNT(*) FROM public_demo_requests").fetchone()[0]>=total:return "limited",None
            c.execute("INSERT INTO public_demo_requests(request_id,fingerprint,created_at) VALUES(?,?,?)",(request_id,fingerprint,current.isoformat()))
            return "reserved",None
    def finish_public_demo(self,request_id,cid):
        with self.tx() as c:
            c.execute("UPDATE public_demo_requests SET conversation_id=? WHERE request_id=? AND conversation_id IS NULL",(cid,request_id))
    def public_demo_turns(self,cid):
        with self.tx() as c:
            if not c.execute("SELECT 1 FROM public_demo_requests WHERE conversation_id=?",(cid,)).fetchone():return None
            return c.execute("SELECT COUNT(*) FROM messages WHERE conversation_id=? AND sender='customer'",(cid,)).fetchone()[0]

    def messages(self,cid):
        with self.tx() as c:
            return [{"sender":r["sender"],"text":self.unseal(r["text"]),"at":r["at"]} for r in c.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY rowid",(cid,))]
    def timeline(self,cid):
        with self.tx() as c: return [dict(r) for r in c.execute("SELECT event,at,detail FROM timeline WHERE conversation_id=? ORDER BY id",(cid,))]
    def inbound(self,cid,text):
        with self.tx() as c:
            self._message(c,cid,"customer",text)
            self._event(c,cid,"CUSTOMER_MESSAGE")
            c.execute("UPDATE conversations SET updated_at=? WHERE id=?",(now(),cid))
    def reply(self,cid,text,*,state=None,lang=None,proposal=None,clear=False,outcome=None,dedupe=None,audit_event=None,audit_detail=None):
        with self.tx() as c:
            if state: c.execute("UPDATE conversations SET state=?,updated_at=? WHERE id=?",(state,now(),cid))
            if lang: c.execute("UPDATE conversations SET lang=? WHERE id=?",(lang,cid))
            if proposal is not None:
                c.execute("UPDATE conversations SET proposal=?,revision=revision+1 WHERE id=?",(self.seal(proposal),cid))
            elif clear: c.execute("UPDATE conversations SET proposal=NULL WHERE id=?",(cid,))
            if outcome:
                c.execute("UPDATE conversations SET outcome=?,resolved_at=? WHERE id=?",(outcome,now(),cid))
            if audit_event:self._event(c,cid,audit_event,audit_detail)
            if text and self._message(c,cid,"agent",text,dedupe):
                self._event(c,cid,"AGENT_MESSAGE")
                return True
            return False
    def reject_pincode(self,cid,payload,lang,reason,retry_text,review_text,*,limit=3):
        """Atomically track actual validation failures, retain the draft, and stop after the cap."""
        with self.tx() as c:
            count=c.execute("SELECT COUNT(*) FROM timeline WHERE conversation_id=? AND event='PINCODE_REJECTED'",(cid,)).fetchone()[0]+1
            exhausted=count>=limit
            state="human_review" if exhausted else "collecting"
            text=review_text if exhausted else retry_text
            proposal={"action":"address","payload":payload}
            c.execute("UPDATE conversations SET state=?,lang=?,proposal=?,revision=revision+1,updated_at=? WHERE id=?",
                      (state,lang,self.seal(proposal),now(),cid))
            # Only reason and count enter the audit timeline, never the PIN or address.
            self._event(c,cid,"PINCODE_REJECTED",{"reason":reason,"attempt":count,"limit":limit})
            if exhausted:self._event(c,cid,"PINCODE_REVIEW_REQUIRED",{"reason":"PINCODE_RETRY_LIMIT","attempt":count})
            if self._message(c,cid,"agent",text):self._event(c,cid,"AGENT_MESSAGE")
            return text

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
    def pending(self,cid=None,*,due_only=False,limit=None):
        with self.tx() as c:
            q="SELECT id FROM operations WHERE state IN ('pending','unknown')"; args=()
            if cid: q+=" AND conversation_id=?";args=(cid,)
            if due_only:q+=" AND (next_retry_at IS NULL OR next_retry_at<=?)";args+= (now(),)
            q+=" ORDER BY CASE WHEN action='opt-out' THEN 0 ELSE 1 END, created_at"
            if limit is not None:q+=" LIMIT ?";args+=(limit,)
            return [r["id"] for r in c.execute(q,args)]
    def attempt(self,oid):
        with self.tx() as c:
            c.execute("UPDATE operations SET attempts=attempts+1,updated_at=? WHERE id=?",(now(),oid))
    def finish(self,oid,result,success_text,*,reconciled=False):
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            if r["state"]=="applied": return False
            cid=r["conversation_id"]; action=r["action"]; state="opted_out" if action=="opt-out" else "resolved"
            current_row=c.execute("SELECT state,tenant,customer_hash FROM conversations WHERE id=?",(cid,)).fetchone()
            current=current_row["state"]
            suppressed=c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(current_row["tenant"],current_row["customer_hash"])).fetchone()
            c.execute("UPDATE operations SET state='applied',result=?,updated_at=? WHERE id=?",(self.seal(result),now(),oid))
            emitted=False
            if (current!="opted_out" and not suppressed) or action=="opt-out":
                c.execute("UPDATE conversations SET state=?,outcome=?,resolved_at=?,updated_at=?,proposal=NULL WHERE id=?",(state,action,now(),now(),cid))
                if success_text: emitted=self._message(c,cid,"agent",success_text,"result:"+oid)
            elif suppressed:
                c.execute("UPDATE conversations SET state='opted_out',updated_at=? WHERE id=?",(now(),cid))
            self._event(c,cid,"TMS_WRITE_APPLIED",{"action":action,"operation_id":oid,"reconciled":reconciled})
            return emitted
    def error(self,oid,error,uncertain):
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            exhausted=uncertain and r["attempts"]>=5
            state="needs_review" if exhausted else "unknown" if uncertain else "rejected"
            retry=(datetime.now(timezone.utc)+timedelta(seconds=min(300,15*2**max(0,r["attempts"]-1)))).isoformat() if state=="unknown" else None
            c.execute("UPDATE operations SET state=?,error_code=?,updated_at=?,next_retry_at=? WHERE id=?",(state,error,now(),retry,oid))
            if r["action"]!="opt-out":
                c.execute("UPDATE conversations SET state=?,updated_at=? WHERE id=?",("write_pending" if state=="unknown" else "human_review",now(),r["conversation_id"]))
            self._event(c,r["conversation_id"],"TMS_WRITE_NEEDS_REVIEW" if exhausted else "TMS_WRITE_UNKNOWN" if uncertain else "TMS_WRITE_REJECTED",{"action":r["action"],"code":error,"operation_id":oid})

    def process_due_reminders(self,now_ts=None,reminder_text=None,reminder_minutes=45,handoff_minutes=60,tenant=None):
        """Atomic due-job step, safe to invoke repeatedly; no external delivery."""
        current=datetime.fromisoformat(now_ts or now())
        counts={"reminded":0,"escalated":0}
        with self.tx() as c:
            q="SELECT * FROM conversations WHERE state='awaiting_reply' AND owner='agent'";args=()
            if tenant is not None:q+=" AND tenant=?";args=(tenant,)
            rows=c.execute(q,args).fetchall()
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
                    self._message(c,cid,"agent",reminder_text(r["lang"],self.unseal(r["record"])["ndr"].get("brand","")),"reminder:"+cid)
                    c.execute("INSERT INTO timeline(conversation_id,event,at,detail) VALUES(?,?,?,?)",(cid,"REMINDER_SENT",current.isoformat(),"{}"))
                    counts["reminded"]+=1
        return counts


    def defer_operation(self,oid,code):
        """Stop automated replay for safety; retain immutable key and audit history."""
        with self.tx() as c:
            r=c.execute("SELECT * FROM operations WHERE id=?",(oid,)).fetchone()
            if not r or r["state"] not in ("pending","unknown"):return
            c.execute("UPDATE operations SET state='needs_review',error_code=?,next_retry_at=NULL,updated_at=? WHERE id=?",(code,now(),oid))
            c.execute("UPDATE conversations SET state='human_review',updated_at=? WHERE id=? AND state!='opted_out'",(now(),r["conversation_id"]))
            self._event(c,r["conversation_id"],"TMS_WRITE_NEEDS_REVIEW",{"action":r["action"],"code":code,"operation_id":oid})

    def cursor(self,tenant):
        with self.tx() as c:
            row=c.execute("SELECT next_page FROM poll_cursor WHERE tenant=?",(tenant,)).fetchone()
            return row["next_page"] if row else 1

    def enqueue_page(self,tenant,events,next_page):
        """Durable queue and cursor advance in the same transaction."""
        ts=now();inserted=0
        with self.tx() as c:
            for ndr in events:
                if c.execute("SELECT 1 FROM conversations WHERE tenant=? AND ndr_id=?",(tenant,ndr["ndr_id"])).fetchone():continue
                inserted+=c.execute("INSERT OR IGNORE INTO ndr_inbox(tenant,ndr_id,awb,event,attempted_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(tenant,ndr["ndr_id"],ndr["awb"],self.seal(ndr),ndr["attempted_at"],ts,ts)).rowcount
            c.execute("""INSERT INTO poll_cursor(tenant,next_page,completed_scans,updated_at) VALUES(?,?,?,?)
                ON CONFLICT(tenant) DO UPDATE SET next_page=excluded.next_page,
                completed_scans=poll_cursor.completed_scans+excluded.completed_scans,updated_at=excluded.updated_at""",
                (tenant,next_page or 1,1 if next_page is None else 0,ts))
        return inserted

    def inbox_due(self,tenant,limit):
        with self.tx() as c:
            rows=c.execute("""SELECT * FROM ndr_inbox WHERE tenant=? AND state='pending'
                AND (next_retry_at IS NULL OR next_retry_at<=?) ORDER BY attempted_at DESC,created_at LIMIT ?""",(tenant,now(),limit)).fetchall()
            return [{**dict(r),"event":self.unseal(r["event"])} for r in rows]

    def conversation_for_ndr(self,tenant,ndr_id):
        with self.tx() as c:
            row=c.execute("SELECT id FROM conversations WHERE tenant=? AND ndr_id=?",(tenant,ndr_id)).fetchone()
            return row["id"] if row else None

    def inbox_done(self,tenant,ndr_id,state="imported",error=None):
        with self.tx() as c:
            c.execute("UPDATE ndr_inbox SET state=?,error_code=?,updated_at=? WHERE tenant=? AND ndr_id=?",(state,error,now(),tenant,ndr_id))

    def inbox_error(self,tenant,ndr_id,code,retry=True):
        with self.tx() as c:
            r=c.execute("SELECT attempts FROM ndr_inbox WHERE tenant=? AND ndr_id=?",(tenant,ndr_id)).fetchone()
            attempts=r["attempts"]+1
            state="pending" if retry and attempts<5 else "needs_review"
            due=(datetime.now(timezone.utc)+timedelta(seconds=min(300,15*2**(attempts-1)))).isoformat() if state=="pending" else None
            c.execute("UPDATE ndr_inbox SET state=?,attempts=?,next_retry_at=?,error_code=?,updated_at=? WHERE tenant=? AND ndr_id=?",(state,attempts,due,code,now(),tenant,ndr_id))

    def worker_counts(self,tenant):
        with self.tx() as c:
            def counts(q,args):return {r["state"]:r["n"] for r in c.execute(q,args)}
            return {"inbox":counts("SELECT state,count(*) n FROM ndr_inbox WHERE tenant=? GROUP BY state",(tenant,)),
                    "conversations":counts("SELECT state,count(*) n FROM conversations WHERE tenant=? GROUP BY state",(tenant,)),
                    "operations":counts("SELECT o.state,count(*) n FROM operations o JOIN conversations v ON v.id=o.conversation_id WHERE v.tenant=? GROUP BY o.state",(tenant,))}


    def list_conversations(self,tenant,limit=100):
        """Tenant-scoped launcher summaries; never serialize encrypted record or secret."""
        with self.tx() as c:
            rows=c.execute("SELECT id,awb,state,lang,owner,record,created_at,updated_at FROM conversations WHERE tenant=? ORDER BY created_at DESC LIMIT ?",(tenant,limit)).fetchall()
            out=[]
            for r in rows:
                ndr=self.unseal(r["record"])["ndr"]
                out.append({"id":r["id"],"awb_tail":r["awb"][-6:],"state":r["state"],"language":r["lang"],"owner":r["owner"],
                            "brand":ndr.get("brand",""),"reason":ndr.get("reason_code",""),"created_at":r["created_at"],"updated_at":r["updated_at"]})
            return out

    def claim_chat_request(self,cid,request_id,text):
        """Persist before invoking the agent. A duplicate cannot run the same turn twice."""
        digest=self.digest("chat-message:"+text)
        with self.tx() as c:
            r=c.execute("SELECT state,text_digest FROM chat_requests WHERE conversation_id=? AND request_id=?",(cid,request_id)).fetchone()
            if r:
                if not hmac.compare_digest(r["text_digest"],digest):return "conflict"
                return r["state"]
            c.execute("INSERT INTO chat_requests VALUES(?,?,?,?,?)",(cid,request_id,digest,"processing",now()))
            return "claimed"

    def finish_chat_request(self,cid,request_id,state="done"):
        with self.tx() as c:
            c.execute("UPDATE chat_requests SET state=? WHERE conversation_id=? AND request_id=?",(state,cid,request_id))

    # Phase 5: tenant-scoped ops read models and atomic handoff operations.
    def ops_rows(self,tenant):
        """One local snapshot; no polling TMS per row. Lists omit customer name/phone/address."""
        with self.tx() as c:
            rows=c.execute("""SELECT v.id,v.awb,v.state,v.lang,v.owner,v.record,v.created_at,v.updated_at,
                EXISTS(SELECT 1 FROM timeline t WHERE t.conversation_id=v.id AND t.event='CUSTOMER_CONTACTED') contacted,
                EXISTS(SELECT 1 FROM messages m WHERE m.conversation_id=v.id AND m.sender='customer') responded,
                (SELECT MIN(o.updated_at) FROM operations o WHERE o.conversation_id=v.id AND o.state='applied'
                  AND o.action IN ('reattempt','address','payment-mode','rto')) action_resolved_at,
                EXISTS(SELECT 1 FROM operations o WHERE o.conversation_id=v.id AND o.state='applied'
                  AND o.action IN ('reattempt','address','payment-mode')) rescue_initiated,
                EXISTS(SELECT 1 FROM operations o WHERE o.conversation_id=v.id AND o.state IN ('pending','unknown','needs_review')) blocked,
                EXISTS(SELECT 1 FROM suppression s WHERE s.tenant=v.tenant AND s.customer_hash=v.customer_hash) suppressed
                FROM conversations v WHERE v.tenant=? ORDER BY v.updated_at DESC,v.id""",(tenant,)).fetchall()
            result=[]
            for r in rows:
                ndr=self.unseal(r["record"])["ndr"]
                result.append({"id":r["id"],"awb_tail":r["awb"][-6:],"state":"opted_out" if r["suppressed"] else r["state"],
                    "owner":r["owner"],"language":r["lang"],"reason":ndr.get("reason_code",""),"brand":ndr.get("brand",""),
                    "created_at":r["created_at"],"updated_at":r["updated_at"],"contacted":bool(r["contacted"]),
                    "responded":bool(r["responded"]),"action_resolved_at":r["action_resolved_at"],
                    "rescue_initiated":bool(r["rescue_initiated"]),"blocked":bool(r["blocked"])})
            return result

    def ops_journal(self,cid):
        with self.tx() as c:
            return [dict(r) for r in c.execute("""SELECT id,action,state,attempts,error_code,created_at,updated_at,next_retry_at
                FROM operations WHERE conversation_id=? ORDER BY created_at,id""",(cid,))]

    def _ops_permitted(self,c,cid,tenant):
        r=c.execute("SELECT * FROM conversations WHERE id=? AND tenant=?",(cid,tenant)).fetchone()
        if not r:return None,"not_found"
        suppressed=c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(tenant,r["customer_hash"])).fetchone()
        if suppressed or r["state"] in ("resolved","closed","opted_out","write_pending"):
            return r,"blocked"
        return r,None

    def ops_handoff(self,cid,tenant,*,takeover,text,lang=None):
        """Transition owner and persist announcement/audit atomically. Never resume an ambiguous write."""
        with self.tx() as c:
            r,error=self._ops_permitted(c,cid,tenant)
            if error:return error
            if takeover:
                if r["owner"]=="human":return "ok"
                c.execute("UPDATE conversations SET owner='human',state='human_review',updated_at=? WHERE id=?",(now(),cid))
                self._event(c,cid,"HUMAN_TAKEOVER")
                self._message(c,cid,"human",text)
                self._event(c,cid,"HUMAN_MESSAGE")
            else:
                if r["owner"]!="human":return "blocked"
                if c.execute("SELECT 1 FROM operations WHERE conversation_id=? AND state IN ('pending','unknown','needs_review')",(cid,)).fetchone():
                    return "unreconciled"
                # Do not allow a stale "yes" after a handoff to trigger an old proposal.
                c.execute("""UPDATE conversations SET owner='agent',state='awaiting_reply',proposal=NULL,
                    revision=revision+1,lang=?,updated_at=? WHERE id=?""",(lang or r["lang"],now(),cid))
                self._event(c,cid,"AGENT_RESUMED")
                self._message(c,cid,"agent",text)
                self._event(c,cid,"AGENT_MESSAGE")
            return "ok"

    def ops_human_reply(self,cid,tenant,text,request_id):
        """Operator message has atomic dedupe, with suppression and ownership check at commit."""
        with self.tx() as c:
            r=c.execute("SELECT * FROM conversations WHERE id=? AND tenant=?",(cid,tenant)).fetchone()
            if not r:return "not_found"
            dedupe="ops:"+cid+":"+request_id
            existing=c.execute("SELECT text FROM messages WHERE dedupe=?",(dedupe,)).fetchone()
            if existing:return "ok" if self.unseal(existing["text"])==text else "conflict"
            r,error=self._ops_permitted(c,cid,tenant)
            if error:return error
            if r["owner"]!="human" or r["state"]!="human_review":return "blocked"
            self._message(c,cid,"human",text,dedupe)
            c.execute("UPDATE conversations SET updated_at=? WHERE id=?",(now(),cid))
            self._event(c,cid,"HUMAN_MESSAGE")
            return "ok"

    def ops_human_inbound(self,cid,text,lang):
        """Collect customer replies during takeover without running the automated agent."""
        with self.tx() as c:
            r=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
            if not r or r["owner"]!="human" or r["state"]!="human_review":return False
            if c.execute("SELECT 1 FROM suppression WHERE tenant=? AND customer_hash=?",(r["tenant"],r["customer_hash"])).fetchone():return False
            self._message(c,cid,"customer",text)
            self._event(c,cid,"CUSTOMER_MESSAGE")
            c.execute("UPDATE conversations SET lang=?,updated_at=? WHERE id=?",(lang,now(),cid))
            return True
