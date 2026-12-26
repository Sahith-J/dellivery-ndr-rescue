"use strict";
const $=id=>document.getElementById(id);
const states={awaiting_reply:"Awaiting reply",collecting:"Collecting details",awaiting_confirmation:"Confirmation",write_pending:"Write pending",resolved:"Resolved",human_review:"Needs review",closed:"Closed",opted_out:"Opted out"};
const reasons={CUSTOMER_NOT_REACHABLE:"Not reachable",ADDRESS_ISSUE:"Address issue",FUTURE_DELIVERY_REQUESTED:"Future delivery",CUSTOMER_REFUSED:"Refused",COD_NOT_READY:"COD issue"};
const languages={en:"English",hinglish:"Hinglish",hi:"Hindi",ta:"Tamil"};
let token="",current=null,selected=null,query={page:1,per_page:25},timer=null,polling=false,mutating=false,lastMessages="",lastTms=null,requestId=null,retryText=null,queryVersion=0;
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
function notice(id,msg,error=false){const n=$(id);n.hidden=!msg;n.textContent=msg||"";n.classList.toggle("error",error)}
function connect(live){$("connection").className="connection "+(live?"live":"off");$("connection").replaceChildren(el("i"),document.createTextNode(live?" Live":" Disconnected"))}
function fmt(s){if(!s)return "—";const d=new Date(s);return Number.isNaN(d.valueOf())?"—":new Intl.DateTimeFormat("en-IN",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Kolkata"}).format(d)}
function pill(s){const n=el("span","pill",states[s]||s||"—");n.dataset.state=s;return n}
function label(s){return (s||"").replaceAll("_"," ").toLowerCase().replace(/^./,c=>c.toUpperCase())}
async function api(path,body){
 const options={headers:{Authorization:"Bearer "+token},cache:"no-store"};
 if(body!==undefined){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(body)}
 const r=await fetch(path,options);if(!r.ok){const d=await r.json().catch(()=>({}));const e=new Error(typeof d.detail==="string"?d.detail:"Request failed");e.status=r.status;throw e}return r.json();
}
function path(suffix=""){return "/api/ops/conversations/"+encodeURIComponent(selected)+suffix}
function setMetrics(d){
 const m=d.metrics;$("m-contacted").textContent=m.contacted;$("m-resolved").textContent=m.resolved;
 $("m-rescue").textContent=m.rescue_pct===null?"—":m.rescue_pct+"%";$("m-rescue-count").textContent=m.rescue_initiated+" of "+m.contacted+" contacted";
 $("m-time").textContent=m.avg_resolution_minutes===null?"—":m.avg_resolution_minutes+" min";$("m-review").textContent=m.review;
 $("total-count").textContent=m.total;$("inbox-count").textContent=d.inbox.pending||0;$("write-count").textContent=m.write_pending;
}
function renderQueue(d){
 setMetrics(d);query.page=d.page;$("page-label").textContent="Page "+d.page+" of "+d.pages;$("prev").disabled=d.page<=1;$("next").disabled=d.page>=d.pages;
 $("queue-count").textContent=d.total+" matching";$("empty").hidden=d.rows.length>0;const rows=$("rows");rows.replaceChildren();
 for(const r of d.rows){
  const tr=el("tr",selected===r.id?"selected":"");const c1=el("td"),b=el("button","row-link","•••• "+r.awb_tail);b.type="button";b.addEventListener("click",e=>{e.stopPropagation();openDetail(r.id)});c1.append(b,el("small","",r.brand||"—"));
  const c2=el("td");c2.append(el("strong","",reasons[r.reason]||r.reason),el("small","",languages[r.language]||r.language));
  const c3=el("td");c3.append(pill(r.state),el("small","",r.owner==="human"?"Human desk":"Automation"));const c4=el("td","",fmt(r.updated_at));
  tr.append(c1,c2,c3,c4);tr.addEventListener("click",()=>openDetail(r.id));rows.append(tr);
 }
}
function renderTimeline(target,items){
 target.replaceChildren();if(!items.length){target.append(el("li","", "No events yet."));return}
 for(const item of [...items].reverse()){
  const li=el("li");li.append(el("strong","",label(item.event)),el("time","",fmt(item.at)));
  const d=item.detail||{};const fields=["reason","action","code","attempt","limit","reconciled"].filter(k=>d[k]!==undefined).map(k=>label(k)+": "+String(d[k]));
  if(fields.length)li.append(el("small","",fields.join(" · ")));target.append(li);
 }
}
function renderDetail(d){
 if(d.id!==selected)return;current=d;$("detail-empty").hidden=true;$("detail").hidden=false;
 $("d-awb").textContent="AWB "+d.awb;$("d-brand").textContent=d.brand||"Shipment";
 $("d-meta").textContent=(reasons[d.reason]||d.reason)+" · "+(languages[d.language]||d.language)+" · "+(d.owner==="human"?"Human desk":"Automation");
 $("d-state").textContent=states[d.state]||d.state;$("d-state").dataset.state=d.state;
 $("takeover").disabled=!d.can_takeover||mutating;$("resume").disabled=!d.can_resume||mutating;$("customer-link").disabled=mutating;
 $("reply-label").textContent=d.can_reply?"Reply as the operations desk":d.state==="opted_out"?"Customer opted out — do not contact.":"Take over an open conversation to respond.";
 $("reply-text").disabled=!d.can_reply||mutating;$("send-reply").disabled=!d.can_reply||mutating||!$("reply-text").value.trim();
 const fingerprint=JSON.stringify(d.messages);
 if(fingerprint!==lastMessages){
  const thread=$("transcript"),nearEnd=thread.scrollHeight-thread.scrollTop-thread.clientHeight<100||!lastMessages;thread.replaceChildren();
  for(const m of d.messages){const msg=el("div","msg "+m.sender);msg.append(el("div","bubble",m.text),el("small","",(m.sender==="customer"?"Customer":m.sender==="human"?"Operator":"Agent")+" · "+fmt(m.at)));thread.append(msg)}
  if(!d.messages.length)thread.append(el("p","subtle","No messages yet."));if(nearEnd)thread.scrollTop=thread.scrollHeight;lastMessages=fingerprint;
 }
 renderTimeline($("timeline"),d.timeline);
 const draft=$("draft");draft.replaceChildren();draft.hidden=!d.draft;
 if(d.draft){draft.append(el("strong","","Unconfirmed draft · "+label(d.draft.action)));for(const [k,v] of Object.entries(d.draft.payload||{})){if(typeof v==="string")draft.append(el("small","",label(k)+": "+v))}draft.append(el("small","","No write is authorized by this draft alone."))}
 $("journal").replaceChildren();
 if(d.brand_policy){const policy=el("div","journal-card");policy.append(el("strong","","Brand policy · "+d.brand_policy.tone),el("small","","Allowed: "+d.brand_policy.allowed_actions.map(label).join(", ")),el("small","","Languages: "+d.brand_policy.languages.map(x=>languages[x]||x).join(", ")));$("journal").append(policy)}
 if(d.unreconciled_write){$("journal").append(el("div","notice error","Unreconciled operation. Do not send a replacement write or resume the agent until it is reconciled."))}
 if(!d.journal.length)$("journal").append(el("p","subtle","No TMS write has been attempted."));
 for(const o of d.journal){const card=el("div","journal-card");card.append(el("strong","",label(o.action)+" · "+label(o.state)),el("small","","Operation "+o.id),el("span","","Attempts: "+o.attempts),el("small","",fmt(o.updated_at)+(o.error_code?" · "+o.error_code:"")));$("journal").append(card)}
}
function switchTab(tab){for(const b of document.querySelectorAll(".tab"))b.classList.toggle("active",b.dataset.tab===tab);for(const p of document.querySelectorAll(".tab-panel"))p.hidden=p.id!=="tab-"+tab}
async function openDetail(id){
 if(mutating)return;selected=id;current=null;lastMessages="";lastTms=null;requestId=null;retryText=null;$("reply-text").value="";$("detail").hidden=true;$("detail-empty").hidden=false;$("tms-data").replaceChildren(el("p","subtle","Not fetched yet."));switchTab("conversation");notice("detail-notice","");
 try{const d=await api("/api/ops/conversations/"+encodeURIComponent(id));if(selected===id){renderDetail(d);await refreshQueue();if(innerWidth<850)$("detail").scrollIntoView({block:"start"})}}catch(e){notice("banner",e.message,true)}
}
async function refreshQueue(){const version=queryVersion,auth=token;const d=await api("/api/ops/query",query);if(version!==queryVersion||auth!==token)return;renderQueue(d);$("sync").textContent="Updated "+new Date().toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata",hour:"2-digit",minute:"2-digit",second:"2-digit"});connect(true)}
async function refresh(){if(!token||polling||mutating)return;polling=true;try{await refreshQueue();if(selected){const id=selected;const d=await api("/api/ops/conversations/"+encodeURIComponent(id));if(selected===id&&!mutating&&token)renderDetail(d)}notice("banner","")}catch(e){connect(false);notice("banner",e.message+" — refresh to retry.",true);if(e.status===401)lock()}finally{polling=false}}
function lock(){queryVersion++;token="";query={page:1,per_page:25};$("filters").reset();selected=null;current=null;lastMessages="";lastTms=null;requestId=null;retryText=null;clearInterval(timer);$("workspace").hidden=true;$("login").hidden=false;$("logout").hidden=true;$("rows").replaceChildren();$("transcript").replaceChildren();$("timeline").replaceChildren();$("journal").replaceChildren();$("draft").replaceChildren();$("tms-data").replaceChildren();for(const id of ["d-awb","d-brand","d-meta","d-state","m-contacted","m-resolved","m-rescue","m-time","m-review","m-rescue-count","queue-count","total-count","inbox-count","write-count"])$(id).textContent="";$("reply-text").value="";$("detail").hidden=true;$("detail-empty").hidden=false;notice("detail-notice","");$("connection").className="connection";$("connection").replaceChildren(el("i"),document.createTextNode(" Locked"))}
$("login-form").addEventListener("submit",async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;token=$("ops-token").value;notice("login-error","");try{await refreshQueue();$("ops-token").value="";$("login").hidden=true;$("workspace").hidden=false;$("logout").hidden=false;timer=setInterval(refresh,5000)}catch(err){token="";notice("login-error",err.message,true)}finally{b.disabled=false}});
$("logout").addEventListener("click",()=>{if(!mutating&&!polling)lock()});$("reload").addEventListener("click",refresh);
function filter(){queryVersion++;query={page:1,per_page:25,search:$("search").value,state:$("state").value,reason:$("reason").value,language:$("language").value,owner:$("owner").value};refresh()}
$("filters").addEventListener("submit",e=>{e.preventDefault();filter()});$("reset").addEventListener("click",()=>{$("filters").reset();filter()});$("review-filter").addEventListener("click",()=>{$("filters").reset();$("state").value="human_review";filter()});
$("prev").addEventListener("click",()=>{if(query.page>1){queryVersion++;query.page--;refresh()}});$("next").addEventListener("click",()=>{queryVersion++;query.page++;refresh()});
for(const tab of document.querySelectorAll(".tab"))tab.addEventListener("click",()=>switchTab(tab.dataset.tab));
async function mutate(suffix,body,message){if(!selected||mutating)return;mutating=true;notice("detail-notice","Working…");if(current)renderDetail(current);try{const d=await api(path(suffix),body);renderDetail(d);notice("detail-notice",message);await refreshQueue();return true}catch(e){notice("detail-notice",e.message,true);return false}finally{mutating=false;if(current)renderDetail(current)}}
$("takeover").addEventListener("click",()=>mutate("/takeover",{},"Operations desk now owns this conversation."));
$("resume").addEventListener("click",()=>{if(window.confirm("Return this chat to the agent? Previous unconfirmed details will be cleared."))mutate("/resume",{},"Agent resumed; a fresh greeting was sent.")});
$("reply-text").addEventListener("input",()=>{$("send-reply").disabled=!current?.can_reply||mutating||!$("reply-text").value.trim()});
$("reply-form").addEventListener("submit",async e=>{e.preventDefault();const text=$("reply-text").value.trim();if(!text||!current?.can_reply||mutating)return;if(retryText!==text){requestId=crypto.randomUUID();retryText=text}const ok=await mutate("/messages",{text,request_id:requestId},"Reply sent.");if(ok){$("reply-text").value="";requestId=null;retryText=null;renderDetail(current)}});
$("customer-link").addEventListener("click",async()=>{if(!selected||mutating)return;const id=selected;const popup=window.open("about:blank","_blank");if(popup)popup.opener=null;try{const d=await api("/api/ops/conversations/"+encodeURIComponent(id)+"/link",{});if(popup)popup.location.href=new URL(d.chat_path,window.location.origin).href;else notice("detail-notice","Pop-up blocked. Allow pop-ups and try again.",true)}catch(e){if(popup)popup.close();notice("detail-notice",e.message,true)}});
$("read-tms").addEventListener("click",async()=>{if(!selected)return;const id=selected;const b=$("read-tms");b.disabled=true;try{const d=await api("/api/ops/conversations/"+encodeURIComponent(id)+"/tms",{});if(selected!==id)return;lastTms=d;const n=$("tms-data");n.replaceChildren(el("strong","",d.status||"Unknown"),el("p","subtle","Payment: "+(d.payment_mode||"—")+" · Opted out: "+(d.opted_out?"Yes":"No")),el("p","subtle","Next attempt: "+(d.next_attempt?d.next_attempt.date+" · "+d.next_attempt.slot:"Not scheduled")));const list=el("ol","timeline");renderTimeline(list,d.timeline);n.append(list)}catch(e){notice("detail-notice",e.message,true)}finally{b.disabled=false}});
